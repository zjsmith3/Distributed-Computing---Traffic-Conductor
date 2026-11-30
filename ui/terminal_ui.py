"""
Simple terminal menu for controlling Traffic Conductor.

Start the Coordinator and road nodes first, then run this.
It talks to the Coordinator over TCP using the same messages
as the rest of the project.
"""

from communication.protocol import send_request
from config.config import load_network_file
from user.routing import find_best_route, get_live_traffic


def ask(prompt):
    """Get a line of text from the user."""
    return input(prompt).strip()


def talk_to_coordinator(network, message):
    """Send one JSON message to the Coordinator and return the reply."""
    host = network["coordinator"]["host"]
    port = network["coordinator"]["port"]
    try:
        return send_request(host, port, message)
    except (OSError, ConnectionError) as error:
        return {
            "type": "ERROR",
            "message": f"Could not reach Coordinator at {host}:{port} ({error})",
        }


def show_dict(data, indent=0):
    """Print a dictionary in a readable way."""
    spaces = "  " * indent
    if not isinstance(data, dict):
        print(spaces + str(data))
        return

    for key, value in data.items():
        if isinstance(value, dict):
            print(f"{spaces}{key}:")
            show_dict(value, indent + 1)
        elif isinstance(value, list):
            if not value:
                print(f"{spaces}{key}: []")
            else:
                print(f"{spaces}{key}: {', '.join(str(item) for item in value)}")
        else:
            print(f"{spaces}{key}: {value}")


def print_menu():
    print()
    print("=" * 40)
    print("  Traffic Conductor Control Menu")
    print("=" * 40)
    print("1. View simulation status")
    print("2. Advance one tick")
    print("3. Play simulation")
    print("4. Pause simulation")
    print("5. Change tick speed")
    print("6. Retry failed tick")
    print("7. View all road statuses")
    print("8. View one road status")
    print("9. Set/clear road accident")
    print("10. Find best route")
    print("0. Quit")
    print("=" * 40)


def view_simulation_status(network):
    print("\n--- Simulation Status ---")
    response = talk_to_coordinator(network, {"type": "GET_SIMULATION_INFO"})
    show_dict(response)


def advance_tick(network):
    print("\n--- Advance Tick ---")
    response = talk_to_coordinator(network, {"type": "ADVANCE_TICK"})
    show_dict(response)


def play_simulation(network):
    print("\n--- Play ---")
    response = talk_to_coordinator(network, {"type": "PLAY"})
    show_dict(response)


def pause_simulation(network):
    print("\n--- Pause ---")
    response = talk_to_coordinator(network, {"type": "PAUSE"})
    show_dict(response)


def change_tick_speed(network):
    print("\n--- Change Tick Speed ---")
    print("Enter a delay between ticks in seconds (0.1 to 10).")
    raw = ask("Speed: ")
    try:
        interval = float(raw)
    except ValueError:
        print("That was not a number.")
        return

    response = talk_to_coordinator(
        network,
        {"type": "SET_TICK_SPEED", "interval": interval},
    )
    show_dict(response)


def retry_failed_tick(network):
    print("\n--- Retry Failed Tick ---")
    response = talk_to_coordinator(network, {"type": "RETRY_TICK"})
    show_dict(response)


def view_all_roads(network):
    print("\n--- All Road Statuses ---")
    response = talk_to_coordinator(network, {"type": "GET_ROAD_STATUS"})
    show_dict(response)


def view_one_road(network):
    print("\n--- One Road Status ---")
    road_id = ask("Road id (example: R01): ").upper()
    response = talk_to_coordinator(
        network,
        {"type": "GET_ROAD_STATUS", "road_id": road_id},
    )
    show_dict(response)


def set_or_clear_accident(network):
    print("\n--- Set / Clear Accident ---")
    road_id = ask("Road id (example: R01): ").upper()
    choice = ask("Type on to set an accident, or off to clear it: ").lower()

    if choice in ("on", "true", "yes", "1"):
        active = True
    elif choice in ("off", "false", "no", "0"):
        active = False
    else:
        print("Please type on or off.")
        return

    response = talk_to_coordinator(
        network,
        {"type": "SET_ACCIDENT", "road_id": road_id, "active": active},
    )
    show_dict(response)


def find_best_route_option(network):
    """Use Edric's routing code with live traffic when possible."""
    print("\n--- Find Best Route ---")
    start = ask("Start road (example: R01): ").upper()
    end = ask("Destination road (example: R30): ").upper()

    roads = network["roads"]
    if start not in roads:
        print(f"Unknown start road: {start}")
        return
    if end not in roads:
        print(f"Unknown destination road: {end}")
        return

    print("Checking live traffic on the roads...")
    traffic = get_live_traffic(roads)
    result = find_best_route(start, end, roads, traffic)

    if result is None:
        print("No route found. Some roads might be offline or blocked.")
        return

    route, total_time = result
    print("Best route:", " -> ".join(route))
    print("Estimated travel time (ticks):", round(total_time, 2))


def run():
    network = load_network_file()
    host = network["coordinator"]["host"]
    port = network["coordinator"]["port"]

    print("Traffic Conductor Terminal UI")
    print(f"This menu talks to the Coordinator at {host}:{port}")
    print("Make sure the Coordinator and road nodes are already running.")

    while True:
        print_menu()
        choice = ask("Choose an option: ")

        if choice == "1":
            view_simulation_status(network)
        elif choice == "2":
            advance_tick(network)
        elif choice == "3":
            play_simulation(network)
        elif choice == "4":
            pause_simulation(network)
        elif choice == "5":
            change_tick_speed(network)
        elif choice == "6":
            retry_failed_tick(network)
        elif choice == "7":
            view_all_roads(network)
        elif choice == "8":
            view_one_road(network)
        elif choice == "9":
            set_or_clear_accident(network)
        elif choice == "10":
            find_best_route_option(network)
        elif choice == "0":
            print("Bye!")
            break
        else:
            print("Not a valid option. Pick a number from the menu.")


if __name__ == "__main__":
    run()
