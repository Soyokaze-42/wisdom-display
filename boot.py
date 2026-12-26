"""Decide who owns the filesystem before code.py runs.

Both sides can never write at once, and the firmware needs to write downloaded
sheet rows, so the microcontroller keeps write access unless both buttons are
held. The wording printed below is from the host's point of view.
"""

import storage
import board
import digitalio


# Without an explicit pull these inputs float and the mode below is undefined.
key1 = digitalio.DigitalInOut(board.D1)
key1.switch_to_input(pull=digitalio.Pull.UP)
key2 = digitalio.DigitalInOut(board.D2)
key2.switch_to_input(pull=digitalio.Pull.UP)

# Hold both keys at boot to hand write access to the computer.
if not (key1.value == False and key2.value == False):
    print("Computer access is Read Only!!")
    storage.remount("/", readonly=False) #Micro can write
else:
    print("Computer access is Read Write.")
