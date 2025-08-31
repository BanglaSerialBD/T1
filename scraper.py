import os
import re
import requests
import random
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

# --- CONFIGURATION (Unchanged) ---
WEB_APP_URL = os.environ.get("WEB_APP_URL")
SEARCH_URLS = [
    "https://www.daraz.com.bd/catalog/?q=shirt", "https://www.daraz.com.bd/catalog/?q=bra",
    "https://www.daraz.com.bd/catalog/?q=air+pods", "https://www.daraz.com.bd/catalog/?q=shoes",
    "https://www.daraz.com.bd/catalog/?q=thongs", "https://www.daraz.com.bd/catalog/?q=condom",
    "https://www.daraz.com.bd/catalog/?q=woman+underwear", "https://www.daraz.com.bd/catalog/?q=jewelry",
    "https://www.daraz.com.bd/catalog/?q=bag", "https://www.daraz.com.bd/catalog/?q=woman+cosmetic",
    "https://www.daraz.com.bd/catalog/?q=watch", "https://www.daraz.com.bd/catalog/?q=sarees",
    "https://www.daraz.com.bd/catalog/?q=pants"
]
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118.0.0.0 Safari/537.36"

# --- ALL HELPER FUNCTIONS (UNCHANGED) ---
def get_existing_products(url):
    """Fetches existing product titles and URLs from the Google Sheet."""
    if not url:
        print("[ERROR] WEB_APP_URL is not set.")
        return set(), set()
    print("\n--- Checking for existing products in Google Sheets... ---")
    try:
        response = requests.get(url, timeout=30)
        response.raise_for_status()
        data = response.json()
        existing_titles = set(data.get('titles', []))
        existing_urls = set(data.get('urls', []))
        print(f"Found {len(existing_titles)} existing titles and {len(existing_urls)} existing URLs.")
        return existing_titles, existing_urls
    except requests.exceptions.RequestException as e:
        print(f"[ERROR] Could not fetch existing product data: {e}")
        return set(), set()

def get_product_urls_from_search_page(page, search_url):
    """This function is unchanged"""
    print(f"--- Fetching search results page: {search_url} ---")
    try:
        page.goto(search_url, timeout=60000, wait_until="domcontentloaded")
        grid_selector = 'div[data-qa-locator="product-item"]'
        page.wait_for_selector(grid_selector, timeout=20000)
    except PlaywrightTimeoutError as e:
        print(f"A timeout occurred while loading the search page. Error: {e}")
        page.screenshot(path="debug_screenshot.png")
        return []
    soup = BeautifulSoup(page.content(), 'html.parser')
    product_urls = []
    product_items = soup.select('div[data-qa-locator="product-item"] a', limit=10)
    for item in product_items:
        if item.has_attr('href'):
            url = item['href']
            product_urls.append("https:" + url if url.startswith('//') else url)
    print(f"Found {len(product_urls)} total URL(s) on page.")
    return product_urls

def scrape_product_details(page, url):
    """This function is unchanged"""
    print(f"Scraping details for: {url}")
    try:
        page.goto(url, timeout=60000, wait_until="domcontentloaded")
        page.wait_for_selector('.pdp-mod-product-badge-title', timeout=15000)
    except PlaywrightTimeoutError:
        print(f"Timeout scraping product details for {url}")
        return {}
    soup = BeautifulSoup(page.content(), 'html.parser')
    title = (soup.find('h1', class_='pdp-mod-product-badge-title').text.strip()
             if soup.find('h1', class_='pdp-mod-product-badge-title') else "Title Not Found")
    price = "Price Not Found"; discount = "N/A"
    price_container = soup.find('div', class_='pdp-product-price')
    if price_container:
        price_span = price_container.find('span', class_=re.compile(r'pdp-price_type_normal'))
        if price_span: price = price_span.text.strip()
        discount_span = price_container.find('span', class_='pdp-product-price__discount')
        if discount_span: discount = discount_span.text.strip()
    return {"title": title, "price": price, "discount": discount, "product_url": url}

def send_data_to_google_sheet(all_details, url):
    """This function is unchanged"""
    if not url: print("[ERROR] WEB_APP_URL is not set."); return
    if not all_details: return
    print("\n--- Sending new products to Google Sheets ---")
    for details in all_details:
        if not details: continue
        try:
            response = requests.post(url, json=details, timeout=20)
            response.raise_for_status()
            print(f"Successfully sent '{details.get('title', 'N/A')[:30]}...'.")
        except requests.exceptions.RequestException as e:
            print(f"[ERROR] Failed to send data: {e}")

def main_scraper():
    print("Starting the full scraping process...")
    
    existing_titles, existing_urls = get_existing_products(WEB_APP_URL)
    selected_url = random.choice(SEARCH_URLS)
    print(f"\nThis run will scrape from: {selected_url}")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_context(user_agent=USER_AGENT).new_page()
        try:
            all_urls_from_page = get_product_urls_from_search_page(page, selected_url)
            
            unique_urls = list(dict.fromkeys(all_urls_from_page))
            print(f"Found {len(unique_urls)} unique product URLs after de-duplication.")

            candidate_urls = [url for url in unique_urls if url not in existing_urls]
            
            if not candidate_urls:
                print("\nAll unique products on this page already exist in the sheet. Exiting.")
                return

            print(f"\nFound {len(candidate_urls)} new URLs to check. Scraping details for title check...")
            
            products_to_add = []
            for url in candidate_urls:
                details = scrape_product_details(page, url)
                if not details or details.get('title') == 'Title Not Found':
                    print(f"Skipping due to invalid details for URL: {url}")
                    continue
                
                if details['title'] in existing_titles:
                    print(f"Skipping product '{details['title'][:40]}...' (title already exists).")
                else:
                    print(f"OK to add: '{details['title'][:40]}...'.")
                    products_to_add.append(details)
                    existing_titles.add(details['title'])
            
            if products_to_add:
                send_data_to_google_sheet(products_to_add, WEB_APP_URL)
            else:
                print("\nNo new products with unique titles were found to add.")

        finally:
            print("\n--- Scraper finished ---")
            browser.close()

if __name__ == "__main__":
    main_scraper()
