import os
import re
import requests
import random
import time
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

# --- CONFIGURATION ---
WEB_APP_URL = os.environ.get("WEB_APP_URL")
TARGET_PRODUCTS_PER_RUN = 2  # This is the new variable to control the product limit.
MAX_PAGES_TO_CHECK = 5       # It will check up to 5 pages of a category before giving up
BASE_DOMAIN = "https://www.daraz.com.bd"
SEARCH_URLS = [
    "https://www.daraz.com.bd/catalog/?q=shirt", "https://www.daraz.com.bd/catalog/?q=bra",
    "https://www.daraz.com.bd/catalog/?q=air+pods", "https://www.daraz.com.bd/catalog/?q=shoes",
    "https://www.daraz.com.bd/catalog/?q=thongs", "https://www.daraz.com.bd/catalog/?q=condom",
    "https://www.daraz.com.bd/catalog/?q=woman+underwear", "https://www.daraz.com.bd/catalog/?q=jewelry",
    "https://www.daraz.com.bd/catalog/?q=bag", "https://www.daraz.com.bd/catalog/?q=woman+cosmetic",
    "https://www.daraz.com.bd/catalog/?q=watch", "https://www.daraz.com.bd/catalog/?q=sarees",
    "https://www.daraz.com.bd/catalog/?q=pants"
]
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36"


def get_existing_products(url):
    """Fetches existing product titles and URLs, and handles the missing secret case."""
    if not url:
        print("\n--- CRITICAL ERROR ---")
        print("[ERROR] WEB_APP_URL secret is not set in GitHub repository settings.")
        print("Please add it under Settings > Secrets and variables > Actions.")
        return None, None
    print("\n--- Checking for existing products in Google Sheets... ---")
    try:
        response = requests.get(url, timeout=30)
        response.raise_for_status()
        data = response.json()
        existing_titles, existing_urls = set(data.get('titles', [])), set(data.get('urls', []))
        print(f"Found {len(existing_titles)} existing titles and {len(existing_urls)} existing URLs.")
        return existing_titles, existing_urls
    except requests.exceptions.RequestException as e:
        print(f"[ERROR] Could not fetch existing product data: {e}")
        return set(), set()

def scrape_product_details(page, url):
    """The robust, final version of our single-product scraper."""
    print(f"Scraping details for: {url}")
    try:
        page.goto(url, timeout=90000, wait_until="domcontentloaded")
        page.wait_for_selector("h1.pdp-mod-product-badge-title", timeout=20000)
        page.evaluate("window.scrollBy(0, window.innerHeight)")
        time.sleep(random.uniform(1, 2))
    except PlaywrightTimeoutError:
        print(f"Timeout: Essential content did not load for {url}.")
        page.screenshot(path="debug_product_page_failure.png")
        return {} 

    soup = BeautifulSoup(page.content(), 'html.parser')
    
    title = (soup.find('h1', class_='pdp-mod-product-badge-title').text.strip() if soup.find('h1', 'pdp-mod-product-badge-title') else "Title Not Found")
    price = "Price Not Found"
    if soup.select_one('span.pdp-price_size_xl'): price = soup.select_one('span.pdp-price_size_xl').text.strip()
    discount = "N/A"
    if soup.find('span', class_='pdp-product-price__discount'): discount = soup.find('span', 'pdp-product-price__discount').text.strip()
    
    image_urls = []
    gallery = soup.find('div', class_='item-gallery')
    if gallery:
        thumbnails = gallery.find_all('img', class_='item-gallery__thumbnail-image')
        for img in thumbnails:
            if img.has_attr('src'):
                high_res = re.sub(r'_\d+x\d+q\d+\.jpg|\.webp', '', img['src'])
                image_urls.append(high_res)
        print(f"Found {len(image_urls)} image(s).")

    return {"title": title, "price": price, "discount": discount, "product_url": url, "image_urls": image_urls}

def send_data_to_google_sheet(all_details, url):
    if not url or not all_details: return
    print(f"\n--- Sending {len(all_details)} new products to Google Sheets ---")
    for details in all_details:
        if not details: continue
        try:
            requests.post(url, json=details, timeout=20)
            print(f"Successfully sent '{details.get('title', 'N/A')[:30]}...'.")
        except requests.exceptions.RequestException as e:
            print(f"Failed to send '{details.get('title', 'N/A')[:30]}...'. Error: {e}")

def main_scraper():
    """The final, intelligent main scraper with pagination and product limit logic."""
    print("--- Starting the full scraping process... ---")
    existing_titles, existing_urls = get_existing_products(WEB_APP_URL)
    if existing_titles is None:
        return

    base_search_url = random.choice(SEARCH_URLS)
    
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(user_agent=USER_AGENT, viewport={'width': 1920, 'height': 1080})
        page = context.new_page()
        products_to_add = []
        try:
            for page_num in range(1, MAX_PAGES_TO_CHECK + 1):
                current_url = f"{base_search_url}&page={page_num}"
                print(f"\n--- Checking Search Page {page_num}: {current_url} ---")
                try:
                    page.goto(current_url, timeout=60000, wait_until="domcontentloaded")
                    page.wait_for_selector('div[data-qa-locator="product-item"]', timeout=20000)
                except PlaywrightTimeoutError:
                    print(f"Could not load search page {page_num}. Ending run for this category.")
                    break
                
                soup = BeautifulSoup(page.content(), 'html.parser')
                page_urls = ["https:" + item['href'] for item in soup.select('div[data-qa-locator="product-item"] a') if item.has_attr('href')]
                
                if not page_urls:
                    print(f"No more products found on page {page_num}. Ending search.")
                    break
                
                candidate_urls = [url for url in list(dict.fromkeys(page_urls)) if url not in existing_urls]
                
                if not candidate_urls:
                    print(f"No new products found on page {page_num}. Continuing to next page...")
                    continue

                print(f"Found {len(candidate_urls)} new potential products. Scraping details...")
                for url in candidate_urls:
                    # NEW LOGIC: Stop scraping from the current page if the target is met.
                    if len(products_to_add) >= TARGET_PRODUCTS_PER_RUN:
                        print(f"Limit of {TARGET_PRODUCTS_PER_RUN} products met. No more scraping for this page.")
                        break
                        
                    details = scrape_product_details(page, url)
                    if details and details.get('title') != 'Title Not Found' and details['title'] not in existing_titles:
                        products_to_add.append(details)
                        existing_titles.add(details['title']) 
                        existing_urls.add(url)
                        print(f"Successfully collected product {len(products_to_add)}/{TARGET_PRODUCTS_PER_RUN}.")
                
                # NEW LOGIC: Stop checking new pages if the target is met.
                if len(products_to_add) >= TARGET_PRODUCTS_PER_RUN:
                    print(f"\nTarget of {TARGET_PRODUCTS_PER_RUN} new products reached. Stopping the search for this run.")
                    break
            
            if products_to_add:
                send_data_to_google_sheet(products_to_add, WEB_APP_URL)
            else:
                print(f"\nNo new products found for this category after checking {MAX_PAGES_TO_CHECK} pages.")
        finally:
            print("\n--- Scraper finished ---")
            browser.close()

if __name__ == "__main__":
    main_scraper()
