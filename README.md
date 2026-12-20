# Amirimen Telegram bot

Starter bot with Telegram Stars checkout for the custom gift catalog and private admin tickets.
Gift fulfillment is manual: after successful payment, the bot sends a ticket to the configured admin.

## Setup

1. Install Python 3.10+.
2. Create a bot with `@BotFather` and copy its token.
3. Get your numeric Telegram user ID (for example, using `@userinfobot`).
4. Copy `.env.example` to `.env` and set `BOT_TOKEN` and `ADMIN_ID`.
5. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
6. Run:
   ```bash
   python bot.py
   ```

## Included

- Main menu: Stars, Premium, gift catalog, NFT Market placeholder, profile, support.
- Gift catalog with the agreed prices (40% markup, rounded to whole Stars).
- Telegram Stars invoice checkout (`currency="XTR"`).
- Pre-checkout validation and successful-payment handling.
- SQLite order history.
- Private admin ticket after successful payment.
- Admin buttons to mark a paid order completed or cancelled.

## Important notes

- Never send your BotFather token to anyone or publish it. Keep it only in your local `.env`.
- The `ADMIN_ID` must be your numeric Telegram user ID. Start the bot after setting it.
- This starter does not yet include prices for Stars/Premium because you have not supplied them.
- Gift illustrations are not embedded as official Telegram gift assets yet. The catalog currently uses emoji labels; official gift sticker assets can be connected in a follow-up step.
- The admin's "cancel" button changes the ticket status only. It does not automatically refund a Stars payment. Refund handling should be added deliberately and tested before launch.
- Test payments and order handling before accepting real customers.
