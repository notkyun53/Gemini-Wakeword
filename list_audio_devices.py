"""
Run this once after plugging in your USB mic:

    python list_audio_devices.py

It prints every audio input device Windows can see, with its index. Find
your USB mic in the list, then put that index in config.yaml under
`input_device:` so the assistant listens on it specifically instead of
whatever Windows currently treats as the default recording device (which
doesn't always switch automatically when you plug something new in).
"""

import sounddevice as sd

print("Input-capable audio devices:\n")
for i, dev in enumerate(sd.query_devices()):
    if dev["max_input_channels"] > 0:
        default_marker = " (current default)" if i == sd.default.device[0] else ""
        print(f"  [{i}] {dev['name']}{default_marker}")

print("\nSet input_device: <index> in config.yaml to use a specific one,")
print("or leave it as null to keep using whatever Windows' default input is.")
