// Public runtime configuration only. Never put AWS credentials or invite tokens here.
window.GRAD_PARTY_CONFIG = Object.freeze({
    apiBaseUrl: "https://8kxuk67bs2.execute-api.us-east-2.amazonaws.com",
    giftOptions: [
        {
            platform: "Venmo",
            recipient: "@DaveJRoc",
            url: "https://venmo.com/code?user_id=1959193212878848971&created=1796675932&printed=true",
            qrImage: "./gift-qr/venmo.svg"
        },
        {
            platform: "Zelle",
            recipient: "Send to 240-606-6326",
            url: "https://enroll.zellepay.com/qr-codes?data=eyJuYW1lIjoiSnVuaW9yIiwidG9rZW4iOiIxMjQwNjA2NjMyNiJ9",
            qrImage: "./gift-qr/zelle.svg"
        },
        {
            platform: "Cash App",
            recipient: "$Coolyos",
            url: "https://cash.app/$Coolyos?qr=1",
            qrImage: "./gift-qr/cashapp.svg"
        }
    ]
});
