import os
import re
import requests
import random
import time
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

# --- CONFIGURATION ---
WEB_APP_URL = os.environ.get("WEB_APP_URL")
TARGET_PRODUCTS_PER_RUN = 3
MAX_PAGES_TO_CHECK = 5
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

# --- NEW, MORE RELIABLE IMAGE VALIDATOR ---
def is_actually_image(url):
    """
    Checks the URL's Content-Type header to confirm it's an image and not an XML error page.
    """
    try:
        response = requests.head(url, headers={'User-Agent': USER_AGENT}, timeout=7, allow_redirects=True)
        # Check if the request was successful and the content type starts with 'image/'
        if response.status_code == 200 and 'image/' in response.headers.get('Content-Type', ''):
            return True
        else:
            # This is where we catch the XML error pages
            print(f"    [Skipping URL] Not a valid image. Status: {response.status_code}, Type: {response.headers.get('Content-Type', 'N/A')}")
            return False
    except requests.exceptions.RequestException as e:
        print(f"    [Skipping URL] Request failed: {e}")
        return False

def scrape_product_details(page, url):
    """
    Scrapes product details and now discards the entire product if no valid images are found.
    """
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
    
    # --- ENHANCED IMAGE VALIDATION LOGIC ---
    validated_image_urls = []
    gallery = soup.find('div', class_='item-gallery')
    if gallery:
        thumbnails = gallery.find_all('img', class_='item-gallery__thumbnail-image')
        if not thumbnails:
             # If there are no images on the page at all, we can proceed.
             print("Product has no images to validate.")
        else:
            print(f"Found {len(thumbnails)} potential image thumbnails. Validating...")
            for img in thumbnails:
                if img.has_attr('src'):
                    # Get the high-resolution URL from the thumbnail source
                    potential_url = "https:" + re.sub(r'_\d+x\d+q\d+\.jpg|\.webp', '', img['src'])
                    
                    # Use our reliable function to check if it's a real image
                    if is_actually_image(potential_url):
                        validated_image_urls.append(potential_url)

            # --- CRITICAL QUALITY CHECK ---
            # If we found thumbnails but NONE of them led to a valid image, discard the product.
            if not validated_image_urls:
                print(f"**DISCARDING PRODUCT '{title[:30]}...'**: All its image URLs led to errors or were not valid images.")
                return {} # Return an empty dictionary to signal failure

    print(f"Found {len(validated_image_urls)} valid image(s).")
    return {"title": title, "price": price, "discount": discount, "product_url": url, "image_urls": validated_image_urls}


def send_single_product_to_sheet(details, url):
    """Sends a single product's data and returns True on success, False on failure."""
    if not url or not details:
        return False
    
    title_preview = details.get('title', 'NA')[:40]
    print(f"--- Attempting to send '{title_preview}...' to Google Sheets ---")
    try:
        response = requests.post(url, json=details, timeout=20)
        response.raise_for_status()
        print(f"    SUCCESS: Data sent successfully.")
        return True
    except requests.exceptions.RequestException as e:
        print(f"    FAILURE: Could not send '{title_preview}...'. Error: {e}")
        return False

def main_scraper():
    """Main scraper that sends products one by one and continues until the target is met."""
    print("--- Starting the full scraping process... ---")
    existing_titles, existing_urls = get_existing_products(WEB_APP_URL)
    if existing_titles is None:
        return

    base_search_url = random.choice(SEARCH_URLS)
    
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(user_agent=USER_AGENT, viewport={'width': 1920, 'height': 1080})
        page = context.new_page()
        
        successfully_sent_count = 0
        
        try:
            for page_num in range(1, MAX_PAGES_TO_CHECK + 1):
                if successfully_sent_count >= TARGET_PRODUCTS_PER_RUN: break
                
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

                print(f"Found {len(candidate_urls)} new potential products. Trying to scrape and send until target is met.")
                for url in candidate_urls:
                    if successfully_sent_count >= TARGET_PRODUCTS_PER_RUN: break
                        
                    details = scrape_product_details(page, url)
                    
                    # The details dictionary will be empty if the images were invalid, so this 'if' handles it perfectly.
                    if details and details.get('title') != 'Title Not Found' and details['title'] not in existing_titles:
                        if send_single_product_to_sheet(details, WEB_APP_URL):
                            successfully_sent_count += 1
                            existing_titles.add(details['title']) 
                            existing_urls.add(url)
                            print(f"Total successful sends so far: {successfully_sent_count}/{TARGET_PRODUCTS_PER_RUN}.")
                
            if successfully_sent_count >= TARGET_PRODUCTS_PER_RUN:
                print(f"\nTarget of {TARGET_PRODUCTS_PER_RUN} successfully sent products reached.")
            
            if successfully_sent_count == 0:
                print(f"\nNo new products were successfully sent after checking up to {MAX_PAGES_TO_CHECK} pages.")
            else:
                print(f"\nFinished run. Total products sent successfully: {successfully_sent_count}")
        finally:
            print("\n--- Scraper finished ---")
            browser.close()

if __name__ == "__main__":
    main_scraper()
