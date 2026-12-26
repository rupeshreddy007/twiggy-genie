from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://twiggy@127.0.0.1:55432/twiggy"
    web_origin: str = "http://localhost:3000"

    # Commerce rules
    travel_min_per_km: float = 3.0
    high_value_limit: int = 2000
    confirmation_ttl_seconds: int = 600
    max_quantity: int = 20

    # Order simulator. The first two stages run in real time so an order can be
    # cancelled; after that, one simulated minute passes per `60 / sim_speed` seconds.
    sim_accept_seconds: int = 20
    sim_prepare_seconds: int = 60
    sim_speed: float = 60.0

    eval_token_ttl_hours: int = 24
    eval_tokens_per_minute: int = 120

    # Accounts. Without these, email sign-up and Google sign-in answer 503.
    brevo_api_key: str = ""
    mail_from: str = ""
    dev_mail_dir: str = ""  # local only: without a Brevo key, write emails here
    google_client_id: str = ""
    google_client_secret: str = ""
    google_token_url: str = "https://oauth2.googleapis.com/token"
    # Where the API and the web app are reached from outside, for OAuth and message links.
    # Empty means "work it out from the request", which is right for local use.
    public_url: str = ""
    web_url: str = "http://localhost:3000"
    # WhatsApp (Meta Cloud API). Without these, the webhook answers 503.
    whatsapp_token: str = ""
    whatsapp_phone_id: str = ""
    whatsapp_app_secret: str = ""
    whatsapp_verify_token: str = ""
    whatsapp_url: str = "https://graph.facebook.com/v23.0"
    whatsapp_number: str = ""  # the business number people message, digits only, for the link
    # Online payment. With no keys, orders are pay-on-delivery only.
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_url: str = "https://api.razorpay.com/v1"
    # Turns "use my location" into a street name. Empty turns that off; the pin still works.
    geocoder_url: str = "https://nominatim.openstreetmap.org/reverse"
    proxy_secret: str = ""  # shared with the web app, so it can vouch for a visitor's address

    # Genie
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    gemini_thinking: str = "low"  # low, medium or high
    port: int = 8000  # Genie reaches our own /mcp on this port
    max_tool_calls: int = 8
    max_lookups: int = 5  # searches and menus in one turn; the rest is kept for the cart

    @property
    def mcp_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/mcp"

    @property
    def sqlalchemy_url(self) -> str:
        _, _, rest = self.database_url.partition("://")
        return f"postgresql+psycopg://{rest}"


settings = Settings()
