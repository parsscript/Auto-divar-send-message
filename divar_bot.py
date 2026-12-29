import asyncio
import csv
import random
from pathlib import Path
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError

# ==================================================
# SETTINGS
# ==================================================

STORE_FILTER = "?goods-business-type=marketplace%2C"

CATEGORIES = [
    {"name": "Passenger Cars", "url": "https://divar.ir/s/tehran/car"},
    {"name": "Apartments for Sale", "url": "https://divar.ir/s/tehran/buy-apartment"},
    {"name": "Apartments for Rent", "url": "https://divar.ir/s/tehran/rent-apartment"},
    {"name": "Mobile Phones", "url": "https://divar.ir/s/tehran/mobile-phones"},
    {"name": "Chairs and Benches", "url": "https://divar.ir/s/tehran/chair-bench"},
    {"name": "Pets and Animals", "url": "https://divar.ir/s/tehran/pets-animals"},
    {"name": "Personal Items", "url": "https://divar.ir/s/tehran/personal-goods"},
    {"name": "Services", "url": "https://divar.ir/s/tehran/services"},
    {"name": "Jobs", "url": "https://divar.ir/s/tehran/jobs"},
    {"name": "TV and Projectors", "url": "https://divar.ir/s/tehran/tv-projector"},
    {"name": "Mobile Phones and Tablets", "url": "https://divar.ir/s/tehran/mobile-tablet"},
    {"name": "Computers", "url": "https://divar.ir/s/tehran/computers"},
    {"name": "Gaming Consoles and Video Games", "url": "https://divar.ir/s/tehran/game-consoles"},
    {"name": "Audio and Video Equipment", "url": "https://divar.ir/s/tehran/video-audio-device"},
    {"name": "Landline Phones", "url": "https://divar.ir/s/tehran/telephone"},
]

CHROME_PATH = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE_PATH = r"C:\Users\OS_10\DivarBotProfile"

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_FILE = BASE_DIR / "divar_ads.csv"
SENT_FILE = BASE_DIR / "sent_ads.txt"
SKIPPED_FILE = BASE_DIR / "skipped_ads.txt"

SCROLL_LIMIT = 40
SCROLL_WAIT = 1200
BATCH_SIZE = 10          # how many candidates to grab before sending
EMPTY_SCROLL_LIMIT = 3   # consecutive scrolls with nothing new = page is done
RELOAD_LIMIT = 2         # how many times to reload the search page when results run out

SEND_BUTTON = "button.kt-chat-input__button[aria-label='ارسال پیام']"
SEND_TIMEOUT = 20000
DELAY_BETWEEN_ADS = (7, 14)  # seconds, random pause between ads

MESSAGE = """سلام وقت بخیر 🌹

من در زمینه طراحی و توسعه وب‌سایت‌های اختصاصی فعالیت می‌کنم و می‌تونم برای کسب‌وکار شما یک وب‌سایت حرفه‌ای، سریع و کاملاً متناسب با نیازتون طراحی کنم.

**امکانات و مزایای طراحی سایت:**

✅ طراحی اختصاصی با کدنویسی از صفر (بدون وردپرس)

✅ پنل مدیریت بسیار ساده برای مدیریت محصولات، سفارش‌ها و محتوای سایت

✅ اتصال خودکار محصولات به ترب

✅ طراحی واکنش‌گرا و سازگار با موبایل، تبلت و کامپیوتر

✅ قابلیت توسعه و اضافه کردن هر امکاناتی که در آینده نیاز داشته باشید

✅ یک ماه پشتیبانی رایگان

✅ یک ماه خدمات اولیه سئو برای شروع بهتر در گوگل

**هزینه طراحی سایت فقط ۱۰ میلیون تومان!**

💰 ۵ میلیون تومان هنگام شروع پروژه

💰 ۵ میلیون تومان پس از تحویل، بررسی و تأیید کامل شما

برای مشاهده نمونه‌کار:
🌐 https://frued.ir

📞 جهت مشاوره و سفارش:
09035576053

اگر تمایلی ندارید، دیگر پیامی ارسال نمی‌کنم. 🌱
"""


# ==================================================
# CATEGORY SELECTION
# ==================================================

def choose_category():
    print("\n========== DIVAR CATEGORY SELECTION ==========")
    print("0. همه آگهی‌ها (صفحه اصلی تهران)")

    for number, category in enumerate(CATEGORIES, start=1):
        print(f"{number}. {category['name']}")

    while True:
        raw_choice = input("\nدسته‌بندی موردنظر را انتخاب کن (شماره): ").strip()

        try:
            choice = int(raw_choice)
        except ValueError:
            print("Please enter a valid number.")
            continue

        if choice == 0:
            base_url = "https://divar.ir/s/tehran"
            selected_name = "همه آگهی‌ها"
            break

        if 1 <= choice <= len(CATEGORIES):
            base_url = CATEGORIES[choice - 1]["url"]
            selected_name = CATEGORIES[choice - 1]["name"]
            break

        print(f"Enter a number between 0 and {len(CATEGORIES)}.")

    selected_url = base_url + STORE_FILTER
    print(f"\nSelected category: {selected_name}")
    print(f"Category URL: {selected_url}")
    return selected_url


# ==================================================
# HISTORY (sent + skipped)
# ==================================================

def load_blocked():
    hrefs = set()
    for file in (SENT_FILE, SKIPPED_FILE):
        if file.exists():
            hrefs.update(file.read_text(encoding="utf-8").splitlines())
    return hrefs


def mark_sent(href):
    with open(SENT_FILE, "a", encoding="utf-8") as file:
        file.write(href + "\n")


def mark_skipped(href):
    with open(SKIPPED_FILE, "a", encoding="utf-8") as file:
        file.write(href + "\n")


# ==================================================
# HARVEST STORE ADS (incremental)
# ==================================================

CARD_SCRIPT = """
elements => elements.map(a => {
    const title = a.querySelector("h2.kt-post-card__title");
    const descriptions = [
        ...a.querySelectorAll(".kt-post-card__description")
    ].map(x => x.innerText.trim());
    const bottom = a.querySelector(".kt-post-card__bottom");
    const location = a.querySelector(
        ".kt-post-card__bottom-description"
    );

    return {
        title: title ? title.innerText.trim() : "",
        href: a.href,
        descriptions: descriptions,
        status: bottom ? bottom.innerText.trim() : "",
        location: location ? location.innerText.trim() : ""
    };
})
"""


async def harvest_ads(page, batch_size, blocked):
    """Scrolls the search page and returns (new store ads, page_is_exhausted)."""
    found = {}
    empty_scrolls = 0

    for _ in range(SCROLL_LIMIT):
        cards = await page.locator("a.kt-post-card__action").evaluate_all(CARD_SCRIPT)

        new_in_round = 0
        for ad in cards:
            href = ad["href"]
            status = " ".join(ad["status"].split())

            if not href or "فروشگاه" not in status:
                continue
            if href in blocked or href in found:
                continue

            found[href] = ad
            new_in_round += 1

        print(f"Harvest - new candidates this round: {new_in_round} "
              f"(batch total: {len(found)})")

        if len(found) >= batch_size:
            return list(found.values())[:batch_size], False

        if new_in_round == 0:
            empty_scrolls += 1
            if empty_scrolls >= EMPTY_SCROLL_LIMIT:
                return list(found.values()), True
        else:
            empty_scrolls = 0

        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await page.wait_for_timeout(SCROLL_WAIT)

    return list(found.values()), len(found) == 0


# ==================================================
# SAVE CSV
# ==================================================

def save_ads(ads):
    try:
        with open(OUTPUT_FILE, "w", newline="", encoding="utf-8-sig") as file:
            writer = csv.DictWriter(
                file,
                fieldnames=["title", "href", "descriptions", "status", "location"],
            )
            writer.writeheader()

            for ad in ads:
                row = ad.copy()
                row["descriptions"] = " | ".join(row["descriptions"])
                writer.writerow(row)

        print("CSV saved:", OUTPUT_FILE)

    except PermissionError:
        print("CSV save failed. Close the file in Excel.")


# ==================================================
# OPEN CHAT, SEND (FULLY AUTOMATIC)
# ==================================================

async def send_to_ad(browser, ad, index, total):
    """Returns True only if the message was actually sent."""
    ad_page = await browser.new_page()
    clicked = False

    print("\n" + "=" * 55)
    print(f"[{index}/{total}] {ad['title']}")
    print("Store status:", ad["status"])
    print("Location:", ad["location"])
    print("=" * 55)

    try:
        await ad_page.goto(
            ad["href"], wait_until="domcontentloaded", timeout=60000
        )
        await ad_page.wait_for_timeout(2500)
    except Exception as error:
        print("\nError opening ad:", error)
        await ad_page.close()
        return False

    # ---- open chat -------------------------------------------------
    try:
        chat_button = ad_page.get_by_text("چت", exact=True).first
        await chat_button.wait_for(state="visible", timeout=12000)
        await chat_button.click()
    except PlaywrightTimeoutError:
        print("No chat button on this ad -> marked as skipped.")
        mark_skipped(ad["href"])
        await ad_page.close()
        return False
    except Exception as error:
        print("Chat button error:", error)
        await ad_page.close()
        return False

    # ---- type and send ---------------------------------------------
    try:
        chat_input = ad_page.locator("textarea#chat-input")
        await chat_input.wait_for(state="visible", timeout=20000)
        await ad_page.wait_for_timeout(1000)
        await chat_input.fill(MESSAGE, timeout=15000)

        if await chat_input.input_value() != MESSAGE:
            print("Message insertion verification failed -> skipped.")
            return False

        send_button = ad_page.locator(SEND_BUTTON)
        await send_button.wait_for(state="visible", timeout=SEND_TIMEOUT)

        # Divar keeps the send button disabled until the text is registered
        for _ in range(30):
            if await send_button.is_enabled():
                break
            await ad_page.wait_for_timeout(300)
        else:
            print("Send button never became enabled -> skipped.")
            return False

        await send_button.click(timeout=SEND_TIMEOUT)
        clicked = True

        # Record immediately so this ad is never messaged twice
        mark_sent(ad["href"])

        # Confirmation: the input clears after a successful send
        for _ in range(40):
            await ad_page.wait_for_timeout(300)
            if await chat_input.input_value() == "":
                print("Message sent.")
                return True

        print("Send not confirmed (marked as sent anyway).")
        return True

    except PlaywrightTimeoutError:
        print("\nTIMEOUT: chat input or send button was not found.")
        print("Current URL:", ad_page.url)
        return clicked

    except Exception as error:
        print("\nError:", error)
        return clicked

    finally:
        await ad_page.close()


# ==================================================
# MAIN
# ==================================================

async def main():
    selected_url = choose_category()

    try:
        target_sends = int(
            input("\nHow many messages do you want to SEND? ")
        )
    except ValueError:
        print("Invalid number.")
        return

    if target_sends < 1:
        print("Enter a number greater than zero.")
        return

    max_attempts = max(target_sends * 10, 50)

    blocked = load_blocked()
    queue = []
    collected = []
    sent_count = 0
    attempts = 0
    exhausted = False
    reloads = 0

    async with async_playwright() as playwright:
        print("\nStarting Chrome...")

        browser = await playwright.chromium.launch_persistent_context(
            user_data_dir=PROFILE_PATH,
            executable_path=CHROME_PATH,
            headless=False,
            viewport=None,
            args=["--start-maximized"],
        )

        try:
            page = browser.pages[0] if browser.pages else await browser.new_page()

            print("\nOpening Divar...")
            await page.goto(
                selected_url, wait_until="domcontentloaded", timeout=60000
            )
            await page.wait_for_timeout(3000)

            while sent_count < target_sends and attempts < max_attempts:

                # --- refill the queue whenever it runs dry -------------
                if not queue:
                    if exhausted:
                        if reloads >= RELOAD_LIMIT:
                            print("\nNo more new store ads available.")
                            break

                        reloads += 1
                        print(f"\nEnd of results. Reloading page "
                              f"({reloads}/{RELOAD_LIMIT})...")
                        await page.goto(
                            selected_url,
                            wait_until="domcontentloaded",
                            timeout=60000,
                        )
                        await page.wait_for_timeout(3000)
                        exhausted = False
                        continue

                    batch, exhausted = await harvest_ads(
                        page, BATCH_SIZE, blocked
                    )

                    if batch:
                        queue.extend(batch)
                        collected.extend(batch)
                        blocked.update(ad["href"] for ad in batch)
                        save_ads(collected)

                    if not queue:
                        continue

                # --- process one ad ------------------------------------
                ad = queue.pop(0)
                attempts += 1

                print(f"\n>>> sent {sent_count}/{target_sends} | "
                      f"attempt {attempts}/{max_attempts}")

                if await send_to_ad(browser, ad, attempts, max_attempts):
                    sent_count += 1
                    print(f">>> progress: {sent_count}/{target_sends} sent")

                if sent_count < target_sends and attempts < max_attempts:
                    pause = random.randint(*DELAY_BETWEEN_ADS)
                    print(f"Waiting {pause}s...")
                    await asyncio.sleep(pause)

            if sent_count >= target_sends:
                print(f"\nDone. Sent {sent_count} message(s).")
            else:
                print(f"\nStopped early. Sent {sent_count}/{target_sends}.")

        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())