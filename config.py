from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Shopify
    shopify_store_domain: str
    shopify_client_id: str
    shopify_client_secret: str
    shopify_api_version: str = "2025-01"

    # Apify
    apify_token: str
    apify_movers_actor: str = "junglee~amazon-bestsellers"
    apify_product_actor: str = "junglee~free-amazon-product-scraper"
    amazon_source_urls: list[str] = [
        "https://www.amazon.co.uk/gp/bestsellers/kitchen",
        "https://www.amazon.co.uk/gp/bestsellers/drugstore",
        "https://www.amazon.co.uk/gp/bestsellers/beauty",
    ]
    amazon_country_code: str = "GB"
    min_reviews: int = 100
    blocked_brands: list[str] = [
        "Apple", "Samsung", "Sony", "Bose", "Beats", "Microsoft",
        "HP", "Dell", "Logitech", "Anker", "JBL",
        "Nike", "Adidas", "Puma", "Under Armour", "Reebok",
    ]
    blocked_category_keywords: list[str] = [
        "Electronics", "Cell Phones", "Computers", "Headphones",
        "TV", "Camera", "Tablet", "Laptop",
        "Books", "Movies", "Music", "Video Games",
        "Clothing", "Shoes",
    ]

    # OpenAI
    openai_api_key: str
    openai_model: str = "gpt-4o-mini"
    openai_image_model: str = "gpt-image-1"

    # Pipeline
    price_markup_percent: int = 30
    products_per_run: int = 10
    scrape_buffer: int = 30
    default_inventory: int = 100

    # Dashboard
    dashboard_user: str = "admin"
    dashboard_pass: str
    port: int = 8090

    def markup_multiplier(self) -> float:
        return 1.0 + (self.price_markup_percent / 100.0)


def get_settings() -> Settings:
    return Settings()
