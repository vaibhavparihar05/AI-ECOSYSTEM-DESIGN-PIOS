from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    DATABASE_URL: str = "postgresql+psycopg://pios:pios_password@localhost:5432/pios"

    JWT_SECRET: str = "dev-secret-change-me"
    JWT_ALG: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    LLM_PROVIDER: str = "ollama"  # ollama | openrouter
    OLLAMA_BASE_URL: str = "http://host.docker.internal:11434"
    OPENROUTER_API_KEY: str = ""

    CHROMA_PERSIST_DIR: str = "./chroma"


settings = Settings()

