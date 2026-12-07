from bs4 import BeautifulSoup

from common.http_client import polite_get

# Rate limiting, retries, timeouts and robots.txt are handled by common.http_client.


def fetch_bol_price(product_url: str) -> dict:
    resp = polite_get(product_url)
    soup = BeautifulSoup(resp.text, "html.parser")

    price = None
    title = None

    # Try main price selector
    price_tag = soup.select_one("[data-test='price']")
    if price_tag:
        raw = price_tag.get_text(strip=True).replace("€", "").replace(",", ".").strip()
        try:
            price = float(raw)
        except ValueError:
            pass

    title_tag = soup.select_one("h1[data-test='title']")
    if title_tag:
        title = title_tag.get_text(strip=True)

    return {"platform": "bol", "url": product_url, "title": title, "price": price}


def fetch_amazon_de_price(product_url: str) -> dict:
    resp = polite_get(product_url)
    soup = BeautifulSoup(resp.text, "html.parser")

    price = None
    title = None

    # Amazon price is split across two spans: whole and fraction
    whole = soup.select_one("span.a-price-whole")
    fraction = soup.select_one("span.a-price-fraction")
    if whole and fraction:
        try:
            price = float(whole.get_text(strip=True).replace(".", "").replace(",", "")
                          + "." + fraction.get_text(strip=True))
        except ValueError:
            pass

    title_tag = soup.select_one("#productTitle")
    if title_tag:
        title = title_tag.get_text(strip=True)

    return {"platform": "amazon_de", "url": product_url, "title": title, "price": price}
