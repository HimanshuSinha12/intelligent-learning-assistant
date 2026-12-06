import os
import mlflow
from dotenv import load_dotenv

load_dotenv()

mlflow.set_tracking_uri(
    os.getenv("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000")
)

mlflow.set_experiment(
    os.getenv("MLFLOW_EXPERIMENT_NAME", "EduSync")
)

# Automatically trace OpenAI SDK calls
mlflow.openai.autolog()