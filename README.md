# maisto-pi

Drive a Maisto Tech Bluetooth RC car with a PS5 controller, using a Raspberry Pi Zero W instead of the phone app.

The car has no physical remote. It only listens to the Maisto TECH phone app over Bluetooth Low Energy, so a gamepad cannot be paired with it directly. This script runs on the Pi, reads the controller and sends the car the same commands the app would. Once it is set up, no phone, computer or network connection is needed.

## Which car is this for?

Tested with exactly one model:

| | |
|---|---|
| Brand and range | Maisto Tech R/C, die-cast metal |
| Model | 2024 Ford Mustang Dark Horse |
| Scale | 1:41 (approximate, as printed on the box) |
| Marked on the box | "Bluetooth App Control", "USB Charge", "Proportional Speed" |
| Bluetooth name | `Maisto Ford Mustang` |

**May work, untested:** other cars controlled by the same Maisto TECH app. According to the [maisto-ble-car](https://github.com/jiacheng-fu/maisto-ble-car) project, the app uses the same commands for all of them. The script connects to any car whose Bluetooth name starts with `Maisto` or `Macan`.

**Will not work:** Maisto cars that come with a 2.4 GHz handheld remote. They do not use Bluetooth.

## Tested hardware and software

- Raspberry Pi Zero W v1.1
- Raspberry Pi OS Lite (32-bit), based on Debian Trixie
- PS5 DualSense controller, connected over Bluetooth

Keyboard control is included, but has only been tested in simulation. Other Raspberry Pi models with Bluetooth and other gamepads have not been tried.

## Installation

You need a Pi with Raspberry Pi OS, internet access for the installation, and SSH or a keyboard and screen.

Copy `maisto_pi.py` to the Pi, then run:

```
sudo python3 maisto_pi.py --install
```

This installs `bluez`, `python3-bleak` and `python3-evdev`, copies the script to `/opt/maisto-pi`, and sets up a systemd service that starts at every boot. The service runs as root so that it can read input devices.

### 1. Test the car

Switch the car on, close the phone app, and run:

```
sudo python3 maisto_pi.py --test
```

The headlights should flash for about five seconds. The car does not move.

### 2. Pair the controller
If the controller is already paired with a PS5, shut the console down first. Otherwise the PS5 may connect to it before the Pi can.

Run `bluetoothctl`, then type `scan on`. Hold **Create** and **PS** together until the light flashes quickly. When `DualSense Wireless Controller` appears, use the address shown next to it:

```
pair XX:XX:XX:XX:XX:XX
trust XX:XX:XX:XX:XX:XX
connect XX:XX:XX:XX:XX:XX
scan off
exit
```

Answer `yes` if you see `Authorize service`. Do not skip `trust`: without it, the controller will not reconnect by itself.

### 3. Start driving

Put the car on the floor, then:

```
sudo systemctl start maisto-pi
```

## Everyday use

1. Power the Pi and wait a minute or two.
2. Switch the car on.
3. Press **PS** on the controller.

## Controls

| Action | PS5 controller | Keyboard |
|---|---|---|
| Forward | R2 | Up or W |
| Reverse | L2 | Down or S |
| Steer | Left stick or D-pad | Left / Right or A / D |
| Headlights on/off | Cross | Space |
| Speed level | Options (cycles 1, 2, 3) | 1, 2, 3 |

The speed level starts at 1, the slowest. The throttle is proportional on the controller. Steering is always full left, centre or full right, because that is all the car supports.

## Safety

**The car keeps following the last command it received.** If it goes out of range while moving, it may not stop. Keep the Pi in the same room, and stay away from stairs and roads.

If only the controller disconnects, the script tells the car to stop once the Pi notices the lost connection.

## Troubleshooting

| Problem | What to try |
|---|---|
| Car not found | Close the phone app, then switch the car off and on again |
| Controller flashes, then switches off | Run `bluetoothctl info XX:XX:XX:XX:XX:XX`. If it says `Trusted: no`, run `bluetoothctl trust XX:XX:XX:XX:XX:XX` and press **PS** |
| Controller no longer connects to the PS5 | Connect it to the console with a USB cable and press **PS** |
| Anything else | Read the log with `journalctl -u maisto-pi -f` |

To stop the script from starting at boot:

```
sudo systemctl disable --now maisto-pi
```

## Credits

The Bluetooth protocol was worked out by Brian Fu in [maisto-ble-car](https://github.com/jiacheng-fu/maisto-ble-car) (MIT), which also documents it in detail. 

## Licence

MIT, see [LICENSE](LICENSE).

This project is not affiliated with or endorsed by Maisto, Ford, Sony or Raspberry Pi. Product names are used only to identify the hardware.
