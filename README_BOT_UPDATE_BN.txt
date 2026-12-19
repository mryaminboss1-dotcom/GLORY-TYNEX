TYNEX GLORY VIP — BOT UPDATE
===========================

এই আপডেটে শুধু Telegram bot-এর verify/referral/coupon flow পরিবর্তন করা হয়েছে।
Website-এর app.py, templates/ এবং assets/ অপরিবর্তিত রাখা হয়েছে।

BOT TOKEN
---------
1) bot_token.txt ফাইলে Telegram BotFather token দিন (এক লাইনে)।
অথবা hosting environment variable:
TG_BOT_TOKEN=আপনার_বট_টোকেন

FORCE JOIN
----------
Bot-কে নিচের চারটি channel-এ ADMIN করুন, যাতে getChatMember দিয়ে
সদস্যতা যাচাই করতে পারে:
- @MrYamimFF1M
- @MrTripleR10
- @TYNEX_OFFICIAL
- @MrTripleR_YT0

REFERRAL / VP LINK
------------------
সাধারণ ইউজারের VIP coupon পেতে ২ জন নতুন Telegram user-কে referral link
দিয়ে bot-এ /start করতে হবে। প্রত্যেক নতুন user-কে চারটি channel-এ join
করার পর referral গণনা হবে। একই Telegram ID দ্বিতীয়বার গণনা হবে না।

যারা referral করতে চান না, তাদের বিকল্প VP Link দেখাতে hosting-এ সেট করুন:
VP_LINK=https://আপনার-vp-link

COUPON
------
সাধারণ ইউজার: ২টি সফল referral এবং আগের coupon-এর ১০ মিনিট পর নতুন coupon।
Admin ID 8017553129: referral/cooldown ছাড়াই coupon।
Coupon code website-এর আগের Coupons tab-এ redeem হবে।

WEBSITE URL
-----------
Hosted HTTPS domain-এ /verify page একবার খোলা হলে bot-এর website button
সেই domain থেকে স্বয়ংক্রিয়ভাবে সেট/আপডেট হবে। Admin settings-এ manual site_url
থাকলে hosted page hit হলে সেটি actual HTTPS host দিয়ে আপডেট হবে।

RUN
---
আগের মতোই:
python app.py

একই TG_BOT_TOKEN দিয়ে একাধিক host-এ একসঙ্গে bot polling চালাবেন না।
একটি মাত্র instance-এ bot worker চালু রাখুন; অন্য instance-এ
TYNEX_EXTERNAL_BOT=1 ব্যবহার করে website-only চালাতে হবে।

নোট: Force Join membership check ঠিকমতো কাজ করার জন্য bot-কে চারটি
channel-এ admin করা আবশ্যক। VP_LINK না দিলে বিকল্প লিংক দেখানো সম্ভব নয়।
