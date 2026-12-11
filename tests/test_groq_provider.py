
from dotenv import load_dotenv

load_dotenv()

from agent.llm_provider import GroqLLMProvider

sample_log = """
databricks.sql.exc.ServerOperationError:
PERMISSION_DENIED: Principal
'krishnavamshit827@gmail.com'
does not have CREATE TABLE on Schema
'selfhealing_dev.devops'.
"""

provider = GroqLLMProvider()

result = provider.generate_diagnosis(sample_log)

print("\n========== GROQ LLM DIAGNOSIS ==========")

for key, value in result.items():
    print(f"{key}: {value}")
