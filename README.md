# LT Message Automation

A local Streamlit app for connecting a Telegram account, syncing chats, choosing recipients, saving message templates, and sending text or media to selected chats through Telethon.

## Install

Run this one-line command from the project directory:

```powershell
python -m pip install streamlit telethon python-dotenv
```

## Configure Telegram API credentials

Create a `.env` file in the project root, next to `app.py`, with your own Telegram API credentials:

```dotenv
API_ID=replace_with_your_api_id
API_HASH=replace_with_your_api_hash
```

Obtain these from [my.telegram.org](https://my.telegram.org) under **API development tools**. Keep `.env` private and do not commit it. The previous credentials, Telegram session, local database, and uploaded media were removed from this project; the app will create fresh local data when run and you will need to log in again.

## Start

Run this one-line command from the project directory:

```powershell
python -m streamlit run app.py
```

Streamlit will print a local URL to open in your browser.

## Usage guide

1. Open **Settings** and enter your Telegram phone number. Select **Send Code**, then enter the verification code (and your 2FA password if prompted) to log in.
2. In **Settings**, select **Sync Now** to import your Telegram dialogs. The Dashboard can also automatically sync when the saved sync is more than 30 minutes old.
3. Open **Recipients** to search and filter your synced chats. Use the `+` button to select or deselect recipients.
4. Optionally use **Automation** to build a selection from chat types, search text, a collection, and a quantity rule. Review the preview, then apply the operation. Collections save reusable recipient lists.
5. Open **Campaign** to write a message or load a template. Optionally upload an image; it is sent with the message as a caption. Choose a fixed or random delay between messages.
6. Use **Test Send** to send the draft to your own Telegram Saved Messages. When ready, select **Start Campaign** to send to the selected recipients. Review the campaign summary and the **Logs** page for outcomes.

The **Scheduler** page is currently a placeholder and does not schedule messages. Only send to chats where you have permission, and follow Telegram's terms and limits.

## Local data and security

The app creates its SQLite database at `data/automation.db`, its Telethon login session at `data/session.session`, and uploaded campaign media under `data/templates/`. These can contain sensitive account or recipient information. Do not share or commit them. Removing the session signs the app out; removing the database clears synced recipients, selections, templates, history, and settings.
