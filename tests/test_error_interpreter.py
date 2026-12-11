
from pathlib import Path
from agent.error_interpreter import ErrorInterpreter


def test_error_interpreter():

    log_file = Path("data/sample_logs/permission_error.log")
    log_content = log_file.read_text(encoding="utf-8")

    interpreter = ErrorInterpreter()

    diagnosis = interpreter.interpret(log_content)

    print("\n========== AI ERROR INTERPRETATION ==========")

    for key, value in diagnosis.items():
        print(f"{key}: {value}")

    print("=============================================")


if __name__ == "__main__":
    test_error_interpreter()
