"""Drive the simulated car for two laps and print what it reports.

Run: python -m project_hybrid.sim_demo
"""

from project_hybrid.protocol import SEND_INTERVAL_S, build_command, parse_notification, stop_command
from project_hybrid.simcar import SimCar
from project_hybrid.tiles import describe_tile, load_tiles

THROTTLE = 25
LAPS = 2


def main() -> None:
    tiles = load_tiles()
    car = SimCar()
    command = build_command(throttle=THROTTLE)
    print("SIMULATION ONLY: no Bluetooth, no real car.")
    print(f"Command frame: {command.hex(' ')}")

    time = 0.0
    last_tile = None
    while car.laps < LAPS and not car.off_track:
        car.receive(command)
        time += SEND_INTERVAL_S
        for data in car.step(SEND_INTERVAL_S):
            tile = parse_notification(data).tile
            if tile != last_tile:
                print(f"{time:6.2f} s  lap {car.laps + 1}  {describe_tile(tile, tiles)}")
                last_tile = tile

    if car.off_track:
        print(f"{time:6.2f} s  the car left the track")
        return

    before = car.distance
    for _ in range(40):
        car.receive(stop_command())
        car.step(SEND_INTERVAL_S)
    print(f"Stop command sent: the car rolled {car.distance - before:.2f} m further and stands still.")


if __name__ == "__main__":
    main()
