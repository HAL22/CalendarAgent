from calender_agent import CalenderAgent


def main():
    agent = CalenderAgent()
    print("Calendar agent ready. Type 'quit' to exit.")
    while True:
        user_input = input("Enter a command: ").strip()
        if not user_input:
            continue
        if user_input.lower() in {"quit", "exit", "q"}:
            break
        response = agent.user_input(user_input)
        print(response)


if __name__ == "__main__":
    main()