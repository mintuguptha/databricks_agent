
from dotenv import load_dotenv

load_dotenv()

from agent.error_interpreter import ErrorInterpreter


def test_error_interpreter():

    log_content = """
    Traceback (most recent call last):
      File "deploy.py", line 25, in create_table
        cursor.execute(sql)
    databricks.sql.exc.ServerOperationError:
    PERMISSION_DENIED: Principal
    'krishnavamshit827@gmail.com' does not have CREATE TABLE
    on Schema 'selfhealing_dev.devops'.
    """

    interpreter = ErrorInterpreter()

    print(
        "Active provider:",
        interpreter.provider.__class__.__name__
    )

    diagnosis = interpreter.interpret(log_content)

    print("\n========== AI ERROR INTERPRETATION ==========")

    for key, value in diagnosis.items():
        print(f"{key}: {value}")

    print("=============================================")


if __name__ == "__main__":
    test_error_interpreter()
