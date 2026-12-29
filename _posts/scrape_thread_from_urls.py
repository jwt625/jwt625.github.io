#%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%
#%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%%

# %% 20241006, load urls and scrape those tweets

import os
import requests
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException, StaleElementReferenceException
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.firefox.options import Options
import time
import json
import re
from datetime import datetime, timezone

print("="*60)
print("TWITTER SCRAPING SCRIPT STARTED")
print("="*60)

# Load configuration
try:
    with open('config.json', 'r') as f:
        config = json.load(f)
    print("Configuration loaded successfully")
except FileNotFoundError:
    print("Error: config.json not found. Please ensure config.json exists in the current directory.")
    exit(1)
except json.JSONDecodeError as e:
    print(f"Error: Invalid JSON in config.json: {e}")
    exit(1)

#%%

def get_original_media_url(url):
    return re.sub(r'&name=\w+', '', url)

def download_media(url, folder, filename):
    response = requests.get(url, stream=True)
    if response.status_code == 200:
        filepath = os.path.join(folder, filename)
        with open(filepath, 'wb') as f:
            for chunk in response.iter_content(1024):
                f.write(chunk)
        return filepath
    return None

def normalize_tweet_text(text):
    """Preserve intentional tweet line breaks while removing Selenium noise."""
    if not text:
        return ''

    text = text.replace('\r\n', '\n').replace('\r', '\n')
    lines = []
    for line in text.split('\n'):
        clean_line = re.sub(r'[ \t]+', ' ', line).strip()
        if clean_line:
            lines.append(clean_line)

    merged_lines = []
    url_start = re.compile(r'^(?:https?://|www\.)')
    for line in lines:
        if merged_lines and merged_lines[-1].endswith('(') and url_start.match(line):
            merged_lines[-1] += line
        else:
            merged_lines.append(line)

    return '\n'.join(merged_lines)

# Logged-out X serves a different frontend: plain <article> nodes inside <main>
# with no data-testid attributes, no <time>, and no User-Name block. The tweet
# body sits in div[dir="auto"][lang], media in img[src*="pbs.twimg.com/media"],
# and the permalink on an a[href="/handle/status/<id>"] anchor. A quoted tweet is
# an <article> nested in a div[role="link"], so it is collected separately.
# Truncated links keep their full URL in the anchor's title attribute.
SSR_EXTRACT_JS = """
function collect(a) {
  function own(sel) {
    return Array.from(a.querySelectorAll(sel)).filter(function (e) { return e.closest('article') === a; });
  }
  var texts = [];
  own('div[dir="auto"][lang]').forEach(function (d) {
    var t = d.innerText || '';
    d.querySelectorAll('a[title^="http"]').forEach(function (l) {
      var shown = (l.innerText || '').trim();
      if (shown.endsWith('…')) t = t.replace(shown, function () { return l.getAttribute('title'); });
    });
    if (t.trim()) texts.push(t.trim());
  });
  var images = [];
  own('img[src*="pbs.twimg.com/media"]').forEach(function (img) {
    var s = img.getAttribute('src');
    if (s && images.indexOf(s) === -1) images.push(s);
  });
  return {text: texts.join('\\n'), images: images};
}
function statusId(links) {
  for (var i = 0; i < links.length; i++) {
    var m = (links[i].getAttribute('href') || '').match(/^\\/[A-Za-z0-9_]{1,15}\\/status\\/(\\d+)$/);
    if (m) return m[1];
  }
  return null;
}
return Array.from(document.querySelectorAll('main article')).filter(function (a) {
  return !a.parentElement.closest('article');
}).map(function (a) {
  var nested = a.querySelector('article');
  var card = nested && nested.closest('div[role="link"]');
  var links = Array.from(a.querySelectorAll('a[href^="/"]')).filter(function (l) {
    return !(card && card.contains(l)) && l.closest('article') === a;
  });
  var out = collect(a);
  out.author = null;
  for (var i = 0; i < links.length && !out.author; i++) {
    var am = (links[i].getAttribute('href') || '').match(/^\\/([A-Za-z0-9_]{1,15})\\/?$/);
    if (am) out.author = am[1];
  }
  out.status_id = statusId(links);
  out.quoted = nested ? collect(nested) : null;
  if (nested) out.quoted.status_id = card ? statusId(card.querySelectorAll('a[href^="/"]')) : null;
  return out;
});
"""

def status_id_to_datetime(status_id):
    """Twitter snowflake -> aware UTC datetime (exact, locale independent)."""
    ts_ms = (int(status_id) >> 22) + 1288834974657
    return datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc)

def download_ssr_images(images, status_id, media_folder):
    """Name images after the tweet they belong to, so a quoted image and the
    original share one file and never overwrite another tweet's image."""
    stamp = status_id_to_datetime(status_id).strftime("%Y%m%d_%H%M%S")
    media = []
    for index, original_url in enumerate(dict.fromkeys(map(get_original_media_url, images))):
        local_path = download_media(original_url, media_folder, f"{stamp}_{index}.jpg")
        if local_path:
            media.append({
                'url': original_url,
                'local_path': os.path.relpath(local_path, start=os.getcwd()),
            })
    return media

def scrape_thread_ssr(driver, url, media_folder, str_user_handle):
    """Collect the thread from the logged-out article layout."""
    handle = str_user_handle.lstrip('@').lower()
    thread_data = {'url': url, 'tweets': []}
    seen_ids = set()
    last_height = driver.execute_script("return document.body.scrollHeight")

    while True:
        for article in driver.execute_script(SSR_EXTRACT_JS):
            status_id = article.get('status_id') or ''
            if not status_id or status_id in seen_ids:
                continue
            if (article.get('author') or '').lower() != handle:
                continue
            seen_ids.add(status_id)

            tweet_data = {
                'text': normalize_tweet_text(article.get('text') or ''),
                'timestamp': status_id_to_datetime(status_id).isoformat(),
                'media': download_ssr_images(article.get('images') or [], status_id, media_folder),
            }

            quoted = article.get('quoted')
            if quoted:
                quoted_id = quoted.get('status_id')
                if not quoted_id:
                    print(f"Warning: no status id for the tweet quoted in {status_id}, its images are skipped")
                tweet_data['quoted'] = {
                    'text': normalize_tweet_text(quoted.get('text') or ''),
                    'media': download_ssr_images(quoted.get('images') or [], quoted_id, media_folder) if quoted_id else [],
                }

            thread_data['tweets'].append(tweet_data)

        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
        time.sleep(2)
        new_height = driver.execute_script("return document.body.scrollHeight")
        if new_height == last_height:
            break
        last_height = new_height

    print(f"Logged-out layout: collected {len(thread_data['tweets'])} tweets from {url}")
    return thread_data

def scrape_tweet(driver, tweet_element, media_folder, tweet_timestamp):
    tweet_data = {}

    # First, check for and click "Show more" button if present
    try:
        show_more_button = tweet_element.find_element(By.CSS_SELECTOR, 'button[data-testid="tweet-text-show-more-link"]')
        if show_more_button.is_displayed():
            print("Found 'Show more' button, clicking to expand tweet...")
            driver.execute_script("arguments[0].click();", show_more_button)
            time.sleep(0.5)  # Wait for content to expand
    except NoSuchElementException:
        # No "Show more" button found, which is fine
        pass
    except Exception as e:
        print(f"Error clicking 'Show more' button: {str(e)}")

    # Extract tweet text with full URLs
    try:
        tweet_text_element = tweet_element.find_element(By.CSS_SELECTOR, 'div[data-testid="tweetText"]')
        tweet_text = tweet_text_element.text

        # Find all links within the tweet text element and extract full URLs
        try:
            links = tweet_text_element.find_elements(By.TAG_NAME, 'a')
            print(f"Found {len(links)} links in tweet")
            for i, link in enumerate(links):
                # Get the visible (potentially truncated) text
                visible_text = link.text
                href_url = link.get_attribute('href')
                print(f"Link {i+1}: visible_text='{visible_text}', href='{href_url}'")

                # APPROACH 1: Try to get URL from visible text first
                full_url = None

                # If visible text looks like a URL, try to reconstruct it
                if visible_text and ('.' in visible_text or visible_text.startswith('http')):
                    # Clean up the visible text and try to make it a complete URL
                    clean_text = visible_text.replace('\n', '').replace('…', '').replace('...', '').strip()
                    if clean_text:
                        if clean_text.startswith('http'):
                            full_url = clean_text
                            print(f"Using visible text as URL: '{full_url}'")
                        elif '.' in clean_text and not clean_text.startswith('.'):
                            full_url = 'https://' + clean_text
                            print(f"Added https:// to visible text: '{full_url}'")

                # APPROACH 2: Try span reconstruction (keeping for debugging)
                try:
                    spans = link.find_elements(By.TAG_NAME, 'span')
                    if spans:
                        print(f"Found {len(spans)} spans in link")
                        url_parts = []
                        for j, span in enumerate(spans):
                            span_text = span.text
                            print(f"  Span {j+1}: '{span_text}'")
                            if span_text and span_text not in ['…', '...']:
                                url_parts.append(span_text)
                            elif span_text in ['…', '...']:
                                print(f"  Found ellipsis span, URL is truncated")
                                break

                        if url_parts and not full_url:
                            reconstructed_url = ''.join(url_parts)
                            print(f"Reconstructed URL from spans: '{reconstructed_url}'")
                            if reconstructed_url.startswith('http'):
                                full_url = reconstructed_url
                            elif '.' in reconstructed_url:
                                full_url = 'https://' + reconstructed_url
                                print(f"Added https:// prefix: '{full_url}'")
                except Exception as span_error:
                    print(f"Error reconstructing URL from spans: {str(span_error)}")

                # Fallback: Try to get the full URL from various attributes
                if not full_url:
                    for attr in ['data-expanded-url', 'title', 'aria-label', 'data-url', 'data-original-url']:
                        full_url = link.get_attribute(attr)
                        if full_url and full_url.startswith('http') and not full_url.startswith('https://t.co'):
                            break

                # If we still don't have a full URL or it's incomplete, try more aggressive methods
                if not full_url or full_url.startswith('https://t.co') or (full_url and ('…' in visible_text or len(visible_text) > len(full_url))):
                    print(f"Trying hover and tooltip methods for incomplete URL: '{full_url}'")
                    try:
                        # Scroll element into view first to avoid viewport issues
                        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", link)
                        time.sleep(0.5)

                        # Hover over the link to potentially trigger tooltip with full URL
                        ActionChains(driver).move_to_element(link).perform()
                        time.sleep(1.0)  # Wait longer for tooltip to appear

                        # Check for tooltip or updated attributes after hover
                        for attr in ['title', 'aria-label', 'data-expanded-url', 'data-full-url', 'data-href']:
                            hover_url = link.get_attribute(attr)
                            if hover_url and hover_url.startswith('http') and not hover_url.startswith('https://t.co'):
                                print(f"Found full URL in {attr}: '{hover_url}'")
                                full_url = hover_url
                                break

                        # Also check if there's a tooltip element that appeared
                        try:
                            # Wait a bit more for tooltip to appear
                            time.sleep(0.5)

                            tooltip_selectors = [
                                '[role="tooltip"]',
                                '.tooltip',
                                '[data-testid*="tooltip"]',
                                '[aria-describedby]',
                                '.r-1loqt21',  # Twitter-specific tooltip class
                                '[data-testid="HoverCard"]',
                                '[data-testid="card.wrapper"]',
                                '.css-1dbjc4n[role="tooltip"]',
                                'div[style*="position: absolute"]'  # Generic positioned tooltip
                            ]

                            for selector in tooltip_selectors:
                                tooltip_elements = driver.find_elements(By.CSS_SELECTOR, selector)
                                for tooltip in tooltip_elements:
                                    if tooltip.is_displayed():  # Only check visible tooltips
                                        tooltip_text = tooltip.text.strip()
                                        if tooltip_text and tooltip_text.startswith('http') and not tooltip_text.startswith('https://t.co'):
                                            print(f"Found full URL in tooltip ({selector}): '{tooltip_text}'")
                                            full_url = tooltip_text
                                            break
                                        # Also check tooltip attributes
                                        for attr in ['title', 'aria-label', 'data-url']:
                                            attr_value = tooltip.get_attribute(attr)
                                            if attr_value and attr_value.startswith('http') and not attr_value.startswith('https://t.co'):
                                                print(f"Found full URL in tooltip {attr}: '{attr_value}'")
                                                full_url = attr_value
                                                break
                                if full_url and not full_url.startswith('https://t.co'):
                                    break
                        except Exception as tooltip_error:
                            print(f"Error checking tooltips: {str(tooltip_error)}")

                    except Exception as hover_error:
                        print(f"Error during hover: {str(hover_error)}")
                        pass

                # Final fallback: try to use JavaScript and smart text parsing
                if not full_url or full_url.startswith('https://t.co'):
                    # Try smart parsing of visible text as last resort
                    if visible_text and not full_url:
                        # Remove ellipsis and clean up
                        clean_visible = visible_text.replace('…', '').replace('...', '').replace('\n', '').strip()
                        if clean_visible and '.' in clean_visible:
                            # Try to guess common URL patterns
                            if clean_visible.startswith(('doi.org/', 'arxiv.org/', 'github.com/', 'youtube.com/')):
                                full_url = 'https://' + clean_visible
                                print(f"Smart fallback - guessed URL: '{full_url}'")
                            elif clean_visible.startswith(('www.')):
                                full_url = 'https://' + clean_visible
                                print(f"Smart fallback - added https to www: '{full_url}'")
                            elif '/' in clean_visible and not clean_visible.startswith('http'):
                                # Looks like a path, try adding https://
                                full_url = 'https://' + clean_visible
                                print(f"Smart fallback - added https to path: '{full_url}'")

                    # Try JavaScript as final attempt
                    if not full_url or full_url.startswith('https://t.co'):
                        try:
                            js_url = driver.execute_script("""
                                var link = arguments[0];
                                // Try to get the actual destination URL
                                if (link.href && !link.href.includes('t.co')) {
                                    return link.href;
                                }
                                // Try to get from data attributes
                                var attrs = ['data-expanded-url', 'data-full-url', 'data-href', 'title'];
                                for (var i = 0; i < attrs.length; i++) {
                                    var url = link.getAttribute(attrs[i]);
                                    if (url && url.startsWith('http') && !url.includes('t.co')) {
                                        return url;
                                    }
                                }
                                return null;
                            """, link)

                            if js_url and js_url.startswith('http') and not js_url.startswith('https://t.co'):
                                print(f"Found full URL via JavaScript: '{js_url}'")
                                full_url = js_url
                        except Exception as js_error:
                            print(f"Error getting URL via JavaScript: {str(js_error)}")

                # If we found a full URL and it's different from the visible text, replace it
                if full_url and visible_text:
                    # Check if we should replace the visible text with the full URL
                    should_replace = False

                    # Case 1: Visible text is clearly truncated (ends with ellipsis)
                    if visible_text.endswith('…') or visible_text.endswith('...'):
                        should_replace = True
                        print(f"URL is truncated (ellipsis): '{visible_text}'")

                    # Case 2: Full URL is significantly longer than visible text
                    elif len(full_url) > len(visible_text) + 10:  # Allow some tolerance
                        should_replace = True
                        print(f"Full URL is much longer: visible={len(visible_text)}, full={len(full_url)}")

                    # Case 3: Visible text doesn't start with http but full URL does
                    elif not visible_text.startswith('http') and full_url.startswith('http'):
                        should_replace = True
                        print(f"Adding missing protocol: '{visible_text}' -> '{full_url}'")

                    # Case 4: Visible text is a subset of the full URL
                    elif visible_text in full_url and len(visible_text) < len(full_url):
                        should_replace = True
                        print(f"Visible text is subset of full URL")

                    if should_replace and visible_text in tweet_text:
                        tweet_text = tweet_text.replace(visible_text, full_url)
                        print(f"✓ Replaced URL: '{visible_text}' -> '{full_url}'")
                    elif full_url:
                        print(f"ℹ Full URL found but not replacing: '{visible_text}' (full: '{full_url}')")

        except Exception as e:
            print(f"Error processing links in tweet: {str(e)}")

        tweet_data['text'] = normalize_tweet_text(tweet_text)
    except NoSuchElementException:
        tweet_data['text'] = ''

    # Extract and process media
    try:
        media_elements = tweet_element.find_elements(By.CSS_SELECTOR, 'div[data-testid="tweetPhoto"] img')
        tweet_data['media'] = []
        for index, elem in enumerate(media_elements):
            media_url = elem.get_attribute('src')
            original_url = get_original_media_url(media_url)
            
            # Create filename based on tweet timestamp
            file_timestamp = tweet_timestamp.strftime("%Y%m%d_%H%M%S")
            filename = f"{file_timestamp}_{index}.jpg"
            
            # Download and save the media
            local_path = download_media(original_url, media_folder, filename)
            
            if local_path:
                tweet_data['media'].append({
                    'url': original_url,
                    'local_path': os.path.relpath(local_path, start=os.getcwd())
                })
    except Exception as e:
        print(f"Error processing media: {str(e)}")

    return tweet_data

def scrape_thread(driver, url, media_folder, str_user_handle):
    driver.get(url)
    time.sleep(2)

    try:
        WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, 'article[data-testid="tweet"]'))
        )
        classic_layout = True
    except TimeoutException:
        classic_layout = False

    if not classic_layout:
        try:
            WebDriverWait(driver, 10).until(
                lambda d: d.execute_script("return document.querySelectorAll('main article').length") > 0
            )
        except TimeoutException:
            print(f"Timeout waiting for tweet to load: {url}")
            return None
        return scrape_thread_ssr(driver, url, media_folder, str_user_handle)

    thread_data = {'url': url, 'tweets': []}
    last_height = driver.execute_script("return document.body.scrollHeight")

    while True:
        # Find all tweets from the specified user
        tweets = driver.find_elements(By.CSS_SELECTOR, 'article[data-testid="tweet"]')
        user_tweets = []
        for tweet in tweets:
            try:
                if str_user_handle.lower() in tweet.find_element(By.CSS_SELECTOR, 'div[data-testid="User-Name"]').text.lower():
                    user_tweets.append(tweet)
            except StaleElementReferenceException:
                # Element became stale while filtering, skip it
                continue

        for tweet in user_tweets:
            try:
                # Check if we've already processed this tweet
                if tweet in [t['element'] for t in thread_data['tweets']]:
                    continue

                # Extract tweet timestamp
                try:
                    time_element = tweet.find_element(By.CSS_SELECTOR, 'time')
                    timestamp = time_element.get_attribute('datetime')
                    tweet_date = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
                    tweet_timestamp = tweet_date.isoformat()
                except NoSuchElementException:
                    tweet_timestamp = ''
                    tweet_date = None

                tweet_data = scrape_tweet(driver, tweet, media_folder, tweet_date)
                tweet_data['timestamp'] = tweet_timestamp
                tweet_data['element'] = tweet  # Store the element for later comparison
                thread_data['tweets'].append(tweet_data)
            except StaleElementReferenceException:
                # Element became stale (DOM changed), skip this tweet
                print(f"Skipping stale element (tweet will be re-processed on next scroll iteration)")
                continue

        # Scroll down to bottom
        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
        time.sleep(2)

        # Calculate new scroll height and compare with last scroll height
        new_height = driver.execute_script("return document.body.scrollHeight")
        if new_height == last_height:
            break
        last_height = new_height

    # Remove the 'element' key from tweet data before returning
    for tweet in thread_data['tweets']:
        del tweet['element']

    return thread_data


print("\n" + "="*60)
print("SECTION 1: BROWSER SETUP AND LOGIN")
print("="*60)

#%% login manually and keep using the same tag
print("Opening Firefox browser...")

# Browser selection: 'chrome' uses a dedicated Chrome user-data dir, 'firefox'
# a dedicated Firefox profile. Both are separate from the daily-use browsers so
# automation prefs and sessions stay isolated.
browser = config.get('browser', 'firefox').lower()

if browser == 'chrome':
    from selenium.webdriver.chrome.options import Options as ChromeOptions
    chrome_options = ChromeOptions()
    user_data_dir = config.get('chrome_user_data_dir')
    if not user_data_dir:
        print("Error: chrome_user_data_dir not found in config.json")
        exit(1)
    chrome_options.add_argument(f"--user-data-dir={user_data_dir}")
    chrome_options.add_argument("--profile-directory=Default")
    chrome_options.add_argument("--no-first-run")
    chrome_options.add_argument("--no-default-browser-check")
    chrome_options.add_argument("--disable-session-crashed-bubble")
    chrome_options.add_argument("--disable-blink-features=AutomationControlled")
    chrome_options.add_argument("--window-size=1920,1080")
    driver = webdriver.Chrome(options=chrome_options)
else:
    from selenium.webdriver.firefox.options import Options as FirefoxOptions
    firefox_options = FirefoxOptions()

    # Use the dedicated scraping Firefox profile where you are logged in.
    # It is a separate copy of the daily profile, so Selenium's automation prefs
    # (geckodriver writes user.js) never touch the profile you browse with.
    profile_path = config.get('firefox_profile_path')
    if not profile_path:
        print("Error: firefox_profile_path not found in config.json")
        exit(1)
    firefox_options.add_argument(f"--profile={profile_path}")

    # Disable telemetry and data reporting (safe options)
    firefox_options.set_preference("toolkit.telemetry.enabled", False)
    firefox_options.set_preference("toolkit.telemetry.unified", False)
    firefox_options.set_preference("datareporting.healthreport.uploadEnabled", False)
    firefox_options.set_preference("datareporting.policy.dataSubmissionEnabled", False)

    # Do not spoof the User-Agent or disable WebRTC: both are strong bot signals
    # and the spoofed UA also invalidates the UA-bound cf_clearance cookie.
    driver = webdriver.Firefox(options=firefox_options)

driver.set_window_size(1920, 1080)
print("Browser opened successfully!")

# Check if user wants to load URLs from existing file
print("\n" + "="*50)
print("URL LOADING OPTIONS")
print("="*50)
print("Choose an option:")
print("1. Load URLs from existing file (skip manual collection)")
print("2. Manually open tabs and collect URLs")
choice = input("Enter your choice (1 or 2): ").strip()

if choice == "1":
    # Load URLs from file
    url_file_path = input("Enter the path to the URL file (e.g., scraping/sorted_tweet_urls_20251005.txt): ").strip()

    # Handle relative paths
    if not url_file_path.startswith('/'):
        url_file_path = os.path.join(os.getcwd(), url_file_path)

    try:
        with open(url_file_path, 'r') as f:
            file_urls = [line.strip() for line in f if line.strip()]

        print(f"✓ Loaded {len(file_urls)} URLs from {url_file_path}")
        print("URLs will be opened one by one during scraping to avoid detection.")

        # Just navigate to Twitter/X homepage to establish session
        print("Opening Twitter/X homepage...")
        driver.get("https://x.com")

        print("\nPlease:")
        print("1. Login to Twitter/X manually in the browser if needed")
        print("2. Press ENTER when you're ready to continue with scraping...")
        input()

        # Skip the manual URL collection section
        skip_manual_collection = True

    except FileNotFoundError:
        print(f"Error: File not found: {url_file_path}")
        print("Falling back to manual URL collection...")
        skip_manual_collection = False
    except Exception as e:
        print(f"Error loading URLs from file: {e}")
        print("Falling back to manual URL collection...")
        skip_manual_collection = False
else:
    skip_manual_collection = False

if not skip_manual_collection:
    print("\nPlease:")
    print("1. Login to Twitter/X manually in the browser")
    print("2. Open multiple tabs with the tweet URLs you want to scrape")
    print("3. Make sure all URLs follow the pattern: https://x.com/jwt0625/status/[tweet_id]")
    print("4. Press ENTER when you're ready to continue...")
    input()

print("\n" + "="*60)
print("SECTION 2: COLLECTING URLS FROM BROWSER TABS")
print("="*60)

#%% get all urls

if skip_manual_collection:
    # URLs were already loaded from file, just use them
    print("Using URLs loaded from file...")
    sorted_urls = []
    for url in file_urls:
        # Extract tweet ID for sorting
        try:
            tweet_id = int(url.split("/")[-1])
            sorted_urls.append((tweet_id, url))
        except ValueError:
            print(f"Warning: Could not extract tweet ID from {url}")
            continue

    # Sort by tweet ID
    sorted_urls = sorted(sorted_urls, key=lambda x: x[0])

    # Use the original filename for consistency
    filename_urls = os.path.basename(url_file_path)
    print(f"Using {len(sorted_urls)} URLs from {filename_urls}")

else:
    # Get the list of all window handles (tabs)
    window_handles = driver.window_handles

    # List to store valid URLs
    urls = []

    # Iterate through each tab and get the URL
    for handle in window_handles:
        driver.switch_to.window(handle)
        url = driver.current_url

        # Check if the URL matches the expected format
        if url.startswith("https://x.com/jwt0625/status/"):
            # Extract the numeric part at the end
            try:
                tweet_id = int(url.split("/")[-1])
                urls.append((tweet_id, url))  # Store as a tuple (tweet_id, url)
            except ValueError:
                # Ignore URLs that don't end with a valid number
                continue

    # Sort the URLs based on the tweet ID (ascending order)
    sorted_urls = sorted(urls, key=lambda x: x[0])

    # Export sorted URLs to a text file
    current_date = datetime.now().strftime("%Y%m%d")
    filename_urls = f"sorted_tweet_urls_{current_date}.txt"
    with open(filename_urls, "w") as file:
        for tweet_id, url in sorted_urls:
            file.write(url + "\n")

    print(f"Found and sorted {len(sorted_urls)} URLs")
    print(f"URLs saved to: {filename_urls}")

print("\n" + "="*60)
print("SECTION 3: SCRAPING TWEETS")
print("="*60)

#%% Setup
media_folder = 'media'
os.makedirs(media_folder, exist_ok=True)
str_user_handle = "@jwt0625"  # Replace with the actual user handle

# Prepare URLs for scraping
if skip_manual_collection:
    # URLs were already loaded from file
    urls = [url for tweet_id, url in sorted_urls]
    str_fn = filename_urls
    print(f"Using {len(urls)} URLs from loaded file")
else:
    # Read URLs from the newly created file
    str_fn = filename_urls
    with open(str_fn, 'r') as f:
        urls = [line.strip() for line in f if line.strip()]
    print(f"Read {len(urls)} URLs from {str_fn}")

# Scrape tweets
threads_data = []
for url in urls:
    thread_data = scrape_thread(driver, url, media_folder, str_user_handle)
    if thread_data:
        threads_data.append(thread_data)
        # Save to JSON file
        with open('scraped_tweets.json', 'w', encoding='utf-8') as f:
            json.dump(threads_data, f, ensure_ascii=False, indent=4)
    time.sleep(1)  # Add a small delay between requests

# Save to JSON file with date in filename
current_date = datetime.now().strftime("%Y%m%d")
json_filename = f'scraped_tweets_{current_date}.json'
with open(json_filename, 'w', encoding='utf-8') as f:
    json.dump(threads_data, f, ensure_ascii=False, indent=4)

print(f"Scraped {len(threads_data)} threads.")
print(f"Data saved to: {json_filename}")

print("\n" + "="*60)
print("SECTION 4: ORGANIZING MEDIA FILES")
print("="*60)

# %%

import shutil
from datetime import datetime

#% Move JPG files to a new folder based on date range

# Get all JPG files in the media folder
media_folder = 'media'
jpg_files = [f for f in os.listdir(media_folder) if f.endswith('.jpg')]

if jpg_files:
    # Extract dates from filenames (assuming format: YYYYMMDD_HHMMSS_index.jpg)
    dates = []
    for jpg in jpg_files:
        try:
            # Extract the date part from the filename (first 8 characters)
            date_str = jpg.split('_')[0]
            if len(date_str) == 8:  # Ensure it's in YYYYMMDD format
                date_obj = datetime.strptime(date_str, '%Y%m%d')
                dates.append(date_obj)
        except (ValueError, IndexError):
            # If filename doesn't match expected format, use creation time as fallback
            creation_time = os.path.getctime(os.path.join(media_folder, jpg))
            dates.append(datetime.fromtimestamp(creation_time))

    # Determine the date range
    min_date = min(dates).strftime("%Y%m%d")
    max_date = max(dates).strftime("%Y%m%d")

    # Create a new folder name based on the date range
    folder_name = f"{min_date}_{max_date}"
    
    # Define target path (go up one directory from _posts to repository root)
    target_path = os.path.join(os.path.dirname(os.getcwd()), "assets", "images", "2026")
    new_folder_path = os.path.join(target_path, folder_name)
    
    # Create the target directory if it doesn't exist
    os.makedirs(new_folder_path, exist_ok=True)

    # Move JPG files to the new folder
    for jpg in jpg_files:
        source_path = os.path.join(media_folder, jpg)
        dest_path = os.path.join(new_folder_path, jpg)
        shutil.move(source_path, dest_path)

    print(f"Moved {len(jpg_files)} JPG files to folder: {new_folder_path}")
else:
    print("No JPG files found in the media folder.")

print("\n" + "="*60)
print("SECTION 5: CREATING MARKDOWN FROM JSON")
print("="*60)

# %%

########################################
# process the json file
########################################
#%%
import json
import os
from datetime import datetime

def format_media(media_item, media_folder):
    file_name = os.path.basename(media_item['local_path'])
    new_path = f"/assets/images/2026/{media_folder}/{file_name}"
    return f"![{file_name}]({new_path})"

def tweet_text_lines(text):
    lines = normalize_tweet_text(text).split('\n')
    cleaned_lines = []
    for line in lines:
        # Tweets often contain their own bullet markers. The markdown writer
        # owns list indentation, so strip source bullets to avoid "- - ...".
        clean_line = re.sub(r'^(?:[-*]|[•])\s+', '', line).strip()
        if clean_line:
            cleaned_lines.append(clean_line)
    return cleaned_lines

def write_numbered_tweet(f, index, text):
    lines = tweet_text_lines(text)
    if not lines:
        f.write(f"{index}.\n")
        return

    f.write(f"{index}. {lines[0]}\n")
    for line in lines[1:]:
        f.write(f"   - {line}\n")

def write_bulleted_tweet(f, text):
    for line in tweet_text_lines(text):
        f.write(f"   - {line}\n")

def write_quoted_tweet(f, tweet, media_folder):
    quoted = tweet.get('quoted')
    if not quoted:
        return
    write_bulleted_tweet(f, quoted['text'])
    for media in quoted['media']:
        f.write("   " + format_media(media, media_folder) + "\n")

def create_markdown(json_file, output_file):
    with open(json_file, 'r', encoding='utf-8') as f:
        data = json.load(f)

    # Determine the date range for the media folder name
    media_dates = [
        datetime.strptime(os.path.basename(media['local_path'])[:8], '%Y%m%d')
        for thread in data
        for tweet in thread['tweets']
        for media in tweet['media'] + tweet.get('quoted', {}).get('media', [])
    ]
    if not media_dates:
        raise ValueError("Cannot determine media folder: no tweets with media found")

    earliest_date = min(media_dates)
    latest_date = max(media_dates)
    media_folder = f"{earliest_date.strftime('%Y%m%d')}_{latest_date.strftime('%Y%m%d')}"

    with open(output_file, 'w', encoding='utf-8') as f:
        for i, thread in enumerate(data, 1):
            print(i)
            if len(thread['tweets']) == 0:
                continue
            # First tweet in the thread
            first_tweet = thread['tweets'][0]
            write_numbered_tweet(f, i, first_tweet['text'])
            
            # Media for the first tweet
            for media in first_tweet['media']:
                f.write(format_media(media, media_folder) + "\n")
            write_quoted_tweet(f, first_tweet, media_folder)
            
            # If there are more tweets in the thread
            if len(thread['tweets']) > 1:
                for tweet in thread['tweets'][1:]:
                    write_bulleted_tweet(f, tweet['text'])
                    # Media for this tweet
                    for media in tweet['media']:
                        f.write("   " + format_media(media, media_folder) + "\n")
                    write_quoted_tweet(f, tweet, media_folder)
            
            f.write("\n")  # Add a blank line between threads


#%%
# json_file = "scraped_tweets_20250420_20250427.json"
json_file = json_filename

# Automatically generate output filename with current date and next OFS index

# Get current date in YYYY-MM-DD format
current_date = datetime.now().strftime("%Y-%m-%d")

# OFS numbers count weeks, not posts, so skipped weeks skip numbers.
# Anchor: OFS-118 was posted on 2026-09-27.
weeks_since_anchor = (datetime.strptime(current_date, "%Y-%m-%d") - datetime(2026, 9, 27)).days / 7
next_ofs_number = 118 + round(weeks_since_anchor)

output_md_file = f"{current_date}-weekly-OFS-{next_ofs_number}.md"
print(f"Generated output filename: {output_md_file}")

# output_file = "tmp.md"
create_markdown(json_file, output_md_file)
print(f"Markdown file '{output_md_file}' has been created.")

print("\n" + "="*60)
print("SECTION 6: EXTRACTING TAGS AND SECTION TITLES USING LLM")
print("="*60)

# %% extract tags and section titles using deepseek

from helpers_LLM import process_with_llm_from_files
from datetime import datetime

output_file = f"output_{datetime.now().strftime('%Y%m%d')}.md"
res = process_with_llm_from_files(config_file='config.json',
                                  prompt_file='prompt_extract_tag_section.md',
                                  content_file=output_md_file,
                                  output_file=output_file)
print(f"LLM processing completed. Output saved to: {output_file}")

print("\n" + "="*60)
print("SECTION 7: PROCESSING MARKDOWN FILES")
print("="*60)

# %%

########################################
# Process markdown files to add header and section titles
########################################
#%%
import re

def process_markdown_files(header_file, output_file, content_file):
    """
    Process markdown files to:
    1. Get the header from standard_header.md
    2. Extract tags from the first markdown codeblock in output.md
    3. Add the extracted tags below the 'tags:' in the header
    4. Add the header to the beginning of weekly-OFS.md
    5. Extract section titles from the second markdown codeblock of output.md
    6. Locate corresponding sections by numerical indices in weekly-OFS.md
    7. Remove numerical indices and insert extracted section titles
    
    Args:
        header_file (str): Path to the header template file
        output_file (str): Path to the output file with extracted tags and titles
        content_file (str): Path to the content file to be modified
    """
    # 1. Read the header template
    with open(header_file, 'r', encoding='utf-8') as f:
        header_content = f.read()

    # Fill the post number into the title, taken from the output filename
    ofs_number = re.search(r'OFS-(\d+)\.md$', content_file).group(1)
    header_content = header_content.replace('(#00)', f'(#{ofs_number})')
    
    # 2. Extract tags from the first markdown codeblock in output.md
    with open(output_file, 'r', encoding='utf-8') as f:
        output_content = f.read()
    
    # Find the first markdown codeblock with tags
    tags_match = re.search(r'```(?:markdown|md)?[ \t]*\n(.*?)\n```', output_content, re.DOTALL)
    if not tags_match:
        raise Exception("Could not find tags in the output file")
    
    tags_content = tags_match.group(1).strip()
    
    # 3. Add the extracted tags below the 'tags:' in the header
    # Find the position of 'tags:' in the header
    tags_pos = header_content.find('tags:')
    if tags_pos == -1:
        raise Exception("Could not find 'tags:' in the header template")
    
    # Insert the tags after 'tags:'
    new_header = header_content[:tags_pos + 5] + '\n' + tags_content + header_content[tags_pos + 5:]
    
    # 5. Extract section titles from the second markdown codeblock
    titles_match = re.search(r'```(?:markdown|md)?[ \t]*\n(.*?)\n```', output_content[tags_match.end():], re.DOTALL)
    if not titles_match:
        raise Exception("Could not find section titles in the output file")
    
    titles_content = titles_match.group(1).strip()
    
    # Parse the titles into a list
    section_titles = []
    for line in titles_content.split('\n'):
        if line.startswith('#'):
            # Extract the title without the leading '#'
            title = line[1:].strip()
            section_titles.append(title)
    
    # 4. Read the content file
    with open(content_file, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # 6. Locate corresponding sections by numerical indices
    # Find all section numbers in the content
    section_pattern = r'^(\d+)\.\s+(.*?)$'
    section_matches = list(re.finditer(section_pattern, content, re.MULTILINE))
    
    # Create a mapping of section numbers to titles
    section_number_to_title = {}
    
    # Match section titles with content sections
    for i, match in enumerate(section_matches):
        section_number = match.group(1)
        section_text = match.group(2)
        
        # If we have a title for this section, use it
        if i < len(section_titles):
            section_number_to_title[section_number] = section_titles[i]
        else:
            # If we don't have a title, keep the original text
            section_number_to_title[section_number] = section_text
    
    # 7. Remove numerical indices and insert extracted section titles
    new_content = content
    for section_number, title in section_number_to_title.items():
        # Replace the section number with the title
        pattern = f'^{section_number}\\.\\s+'
        replacement = f'# {title}\n\n'
        new_content = re.sub(pattern, replacement, new_content, flags=re.MULTILINE)
    
    # Combine the header and the modified content
    final_content = new_header + '\n\n' + new_content
    
    # Write the final content back to the content file
    with open(content_file, 'w', encoding='utf-8') as f:
        f.write(final_content)
    
    print(f"Successfully processed markdown files and updated {content_file}")

# Example usage:
process_markdown_files('standard_header.md',
                       output_file, output_md_file)

print("\n" + "="*60)
print("SECTION 8: CLEANING UP FILES")
print("="*60)

# %%
# Move files to scraping folder
scraping_folder = 'scraping'
os.makedirs(scraping_folder, exist_ok=True)

# Get all files in _posts directory
# posts_dir = '_posts'
posts_dir = '.'
for filename in os.listdir(posts_dir):
    # Check if file starts with any of the specified prefixes
    if filename.startswith(('output_', 'scraped_', 'sorted_')):
        source_path = os.path.join(posts_dir, filename)
        dest_path = os.path.join(scraping_folder, filename)
        shutil.move(source_path, dest_path)
        print(f"Moved {filename} to {scraping_folder}")

print("Finished moving files to scraping folder")

print("\n" + "="*60)
print("SCRIPT COMPLETED SUCCESSFULLY!")
print("="*60)
print(f"Final blog post created: {output_md_file}")
print("All temporary files moved to 'scraping' folder")

# %%
input()
