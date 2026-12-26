"""Settings from a phone: a small web page served on the board's own network.

handle() is the whole of the page and touches no hardware; serve() feeds it
from sockets, and answers every DNS query with the board's address so that a
phone opens the page by itself on joining.
"""

import settings_tui
import time

MAX_REQUEST = 8192
STYLE = ("body{font:18px sans-serif;max-width:30em;margin:1em auto;padding:0 1em}"
         "label{display:block;margin:1em 0 .2em}small{color:#555}b{color:#b00}"
         "input,select,button{font:inherit;width:100%;box-sizing:border-box;padding:.5em}"
         "button{margin:1.5em 0}")


def escape(text):
    """Make text safe inside HTML and its attributes."""
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def decode_form(body):
    """Decode a urlencoded form.

    Args:
        body: The request body, as bytes.

    Returns:
        A dict of field name to text.
    """
    fields = {}
    for pair in body.split(b"&"):
        name, _, value = pair.partition(b"=")
        parts = value.replace(b"+", b" ").split(b"%")
        out = parts[0]
        for part in parts[1:]:
            try:
                out += bytes([int(part[:2].decode(), 16)]) + part[2:]
            except ValueError:
                out += b"%" + part
        try:
            fields[name.decode()] = out.decode("utf-8")
        except UnicodeError:
            pass # not from our page
    return fields


def form_page(values, networks, errors):
    """Build the settings page.

    Args:
        values: What to fill the fields with, by key. Passwords are never sent.
        networks: Names of the networks in range.
        errors: Complaints by key.

    Returns:
        HTML.
    """
    out = ["<h1>Display settings</h1><form method=post action=/ accept-charset=utf-8>"]
    for setting in settings_tui.SETTINGS:
        key, value = setting.key, values[setting.key]
        out.append(f"<label for={key}>{escape(setting.label)}</label>")
        if setting.kind == "choice":
            out.append(f"<select id={key} name={key}>")
            for option in setting.options:
                chosen = " selected" if option == value else ""
                out.append(f"<option{chosen}>{escape(option)}</option>")
            out.append("</select>")
        elif setting.kind == "secret":
            out.append(f"<input id={key} name={key} type=password "
                       'placeholder="leave empty to keep the current one">')
        else:
            extra = " list=networks" if key == "CIRCUITPY_WIFI_SSID" else ""
            out.append(f'<input id={key} name={key} value="{escape(value)}"{extra} '
                       "autocapitalize=off autocorrect=off>")
        if key in errors:
            out.append(f"<b>{escape(errors[key])}</b><br>")
        out.append(f"<small>{escape(setting.note)}</small>")
    out.append("<datalist id=networks>")
    for name in networks:
        out.append(f'<option value="{escape(name)}">')
    out.append("</datalist><button>Save and restart</button></form>")
    return "".join(out)


def respond(content, status="200 OK"):
    """Wrap HTML in a page and an HTTP response, as bytes."""
    body = ("<!DOCTYPE html><meta charset=utf-8><meta name=viewport "
            "content='width=device-width'><title>Display settings</title>"
            f"<style>{STYLE}</style>{content}").encode("utf-8")
    return (f"HTTP/1.1 {status}\r\nContent-Type: text/html; charset=utf-8\r\n"
            f"Content-Length: {len(body)}\r\nCache-Control: no-store\r\n"
            "Connection: close\r\n\r\n").encode() + body


def handle(request, path, networks):
    """Answer one HTTP request, saving the settings if it is a good form.

    Args:
        request: The whole request, as bytes.
        path: Path to settings.toml.
        networks: Names of the networks in range.

    Returns:
        A (response bytes, saved) pair.
    """
    values = settings_tui.read_settings(path)
    if not request.startswith(b"POST "):
        # Every address gives the page, which is what makes a phone's check for
        # a captive network open it.
        return respond(form_page(values, networks, {})), False

    fields = decode_form(request.split(b"\r\n\r\n", 1)[1])
    errors = {}
    same_network = fields.get("CIRCUITPY_WIFI_SSID", "").strip() == values["CIRCUITPY_WIFI_SSID"]
    for setting in settings_tui.SETTINGS:
        if setting.key not in fields:
            continue
        raw = fields[setting.key]
        if setting.kind == "secret" and not raw and same_network:
            continue # left alone; for another network, empty means an open one
        try:
            values[setting.key] = setting.parse(raw)
        except ValueError as error:
            values[setting.key] = raw
            errors[setting.key] = str(error)
    if not values["CIRCUITPY_WIFI_SSID"]:
        errors["CIRCUITPY_WIFI_SSID"] = "a network is needed"
    if errors:
        return respond(form_page(values, networks, errors)), False
    try:
        settings_tui.write_settings(path, values)
    except OSError as error:
        return respond(f"<h1>Could not save</h1><p>{escape(error)}"), False
    return respond("<h1>Saved</h1><p>The display is restarting. The first card can "
                   "take a few minutes. If it cannot join the network it will say so."), True


def dns_answer(query, address):
    """Answer a DNS query, whatever the name, with one address.

    Args:
        query: The datagram.
        address: Dotted IPv4 address to give.

    Returns:
        The reply, or None if the query makes no sense.
    """
    end = query.find(b"\x00", 12)
    if len(query) < 17 or end < 0 or end + 5 > len(query):
        return None
    question = query[12:end + 5]
    wants_ipv4 = question[-4:-2] == b"\x00\x01"
    head = (query[:2] + b"\x81\x80\x00\x01" + (b"\x00\x01" if wants_ipv4 else b"\x00\x00")
            + b"\x00\x00\x00\x00")
    if not wants_ipv4:
        return head + question
    return (head + question + b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x3c\x00\x04"
            + bytes([int(part) for part in address.split(".")]))


def read_request(connection):
    """Read a whole HTTP request, or as much as arrives before the timeout."""
    buffer = bytearray(1024)
    request = b""
    while len(request) < MAX_REQUEST:
        try:
            count = connection.recv_into(buffer)
        except OSError:
            break
        if not count:
            break
        request += bytes(buffer[:count])
        head, gap, body = request.partition(b"\r\n\r\n")
        if gap:
            length = 0
            for line in head.split(b"\r\n"):
                if line.lower().startswith(b"content-length:"):
                    try:
                        length = int(line.split(b":")[1].decode())
                    except ValueError:
                        pass
            if len(body) >= length:
                return request
    return b"" # never finished


def serve(pool, address, path, networks, idle, tick, ports=(80, 53)):
    """Serve the page until settings are saved or nobody is using it.

    Args:
        pool: A socketpool.SocketPool.
        address: The board's own address.
        path: Path to settings.toml.
        networks: Names of the networks in range.
        idle: Seconds without a request before giving up.
        tick: Called often; returning True gives up at once.
        ports: The HTTP and DNS ports.

    Returns:
        Whether settings were saved.
    """
    web = pool.socket(pool.AF_INET, pool.SOCK_STREAM)
    names = pool.socket(pool.AF_INET, pool.SOCK_DGRAM)
    packet = bytearray(512)
    try:
        web.setsockopt(pool.SOL_SOCKET, pool.SO_REUSEADDR, 1)
        web.bind(("0.0.0.0", ports[0]))
        web.listen(4)
        web.settimeout(0)
        names.bind(("0.0.0.0", ports[1]))
        names.settimeout(0)
        deadline = time.monotonic() + idle
        while time.monotonic() < deadline and not tick():
            try:
                count, sender = names.recvfrom_into(packet)
                reply = dns_answer(bytes(packet[:count]), address)
                if reply:
                    names.sendto(reply, sender)
            except OSError:
                pass # nothing waiting
            try:
                connection, _ = web.accept()
            except OSError:
                time.sleep(0.02)
                continue
            saved = False
            try:
                # Phones open spare connections and leave them silent, so do
                # not wait long for one to speak.
                connection.settimeout(2)
                request = read_request(connection)
                if request:
                    deadline = time.monotonic() + idle
                    response, saved = handle(request, path, networks)
                    sent = 0
                    while sent < len(response):
                        sent += connection.send(response[sent:])
            except OSError as error:
                print(f"Setup page: {error}")
            finally:
                connection.close()
            if saved:
                time.sleep(1) # let the reply reach the phone
                return True
    finally:
        web.close()
        names.close()
    return False
