import requests

BOT_TOKEN = "8723380172:AAFJFAd8WtLJFRczRMB5Rlc_id0gDW39BYc"
CHAT_ID = "8588568267"

def send_message(text):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

    requests.post(url, data={
        "chat_id": CHAT_ID,
        "text": text
    })