"""Every sentence the agent can send, in four languages.

Replies are fixed text on purpose. A model that writes freely can promise a refund; a template cannot.
"""
from datetime import date

T: dict[str, dict[str, str]] = {
    # openers, one per failure reason
    "open_CUSTOMER_NOT_REACHABLE": {
        "en": "Our courier came with your {brand} order ({item}) but could not reach you. When should we bring it again? You can say, for example, \"tomorrow evening\".",
        "hinglish": "Hamara courier aapka {brand} order ({item}) lekar aaya tha, par aapse baat nahi ho payi. Dobara kab laayein? Jaise \"kal shaam\".",
        "hi": "हमारा कूरियर आपका {brand} ऑर्डर ({item}) लेकर आया था, पर आपसे संपर्क नहीं हो पाया। दोबारा कब लाएँ? जैसे \"कल शाम\"।",
        "ta": "உங்கள் {brand} ஆர்டரை ({item}) எங்கள் கூரியர் கொண்டு வந்தார், ஆனால் உங்களைத் தொடர்பு கொள்ள முடியவில்லை. மீண்டும் எப்போது கொண்டு வரலாம்? உதாரணமாக \"நாளை மாலை\"."},
    "open_FUTURE_DELIVERY_REQUESTED": {
        "en": "You asked us to bring your {brand} order ({item}) later. Which day and time suits you: morning, afternoon or evening?",
        "hinglish": "Aapne apna {brand} order ({item}) baad mein laane ko kaha tha. Kaunsa din aur time theek rahega: subah, dopahar ya shaam?",
        "hi": "आपने अपना {brand} ऑर्डर ({item}) बाद में लाने को कहा था। कौन सा दिन और समय ठीक रहेगा: सुबह, दोपहर या शाम?",
        "ta": "உங்கள் {brand} ஆர்டரை ({item}) பிறகு கொண்டு வரச் சொன்னீர்கள். எந்த நாள், எந்த நேரம் வசதி: காலை, மதியம் அல்லது மாலை?"},
    "open_ADDRESS_ISSUE": {
        "en": "Our courier could not find the address for your {brand} order ({item}). Please send the house number and street, a landmark nearby, and the 6-digit pincode.",
        "hinglish": "Hamare courier ko aapke {brand} order ({item}) ka address nahi mila. Please ghar ka number aur gali, paas ka landmark, aur 6 digit ka pincode bhejiye.",
        "hi": "हमारे कूरियर को आपके {brand} ऑर्डर ({item}) का पता नहीं मिला। कृपया घर का नंबर और गली, पास का लैंडमार्क, और 6 अंकों का पिनकोड भेजिए।",
        "ta": "உங்கள் {brand} ஆர்டருக்கான ({item}) முகவரியை எங்கள் கூரியரால் கண்டுபிடிக்க முடியவில்லை. வீட்டு எண் மற்றும் தெரு, அருகிலுள்ள அடையாளம், 6 இலக்க பின்கோடு ஆகியவற்றை அனுப்புங்கள்."},
    "open_CUSTOMER_REFUSED": {
        "en": "Our courier noted that your {brand} order ({item}) was not accepted. Would you still like it? Tell us a day and time to deliver, or say \"return it\".",
        "hinglish": "Hamare courier ne bataya ki aapka {brand} order ({item}) liya nahi gaya. Kya aapko ab bhi chahiye? Delivery ka din aur time bataiye, ya \"wapas le jao\" likhiye.",
        "hi": "हमारे कूरियर ने बताया कि आपका {brand} ऑर्डर ({item}) लिया नहीं गया। क्या आपको यह अब भी चाहिए? डिलीवरी का दिन और समय बताइए, या \"वापस ले जाइए\" लिखिए।",
        "ta": "உங்கள் {brand} ஆர்டர் ({item}) ஏற்கப்படவில்லை என்று எங்கள் கூரியர் தெரிவித்தார். இது இன்னும் வேண்டுமா? டெலிவரிக்கான நாளையும் நேரத்தையும் சொல்லுங்கள், அல்லது \"திருப்பி அனுப்புங்கள்\" என்று எழுதுங்கள்."},
    "open_COD_NOT_READY": {
        "en": "Cash was not ready when our courier brought your {brand} order ({item}, ₹{amount}). Would you like to pay online instead, or should we come again on another day for cash?",
        "hinglish": "Jab courier aapka {brand} order ({item}, ₹{amount}) laaya tab cash ready nahi tha. Kya aap online pay karna chahenge, ya hum kisi aur din cash ke liye aayein?",
        "hi": "जब कूरियर आपका {brand} ऑर्डर ({item}, ₹{amount}) लाया तब नकद तैयार नहीं था। क्या आप ऑनलाइन भुगतान करना चाहेंगे, या हम किसी और दिन नकद के लिए आएँ?",
        "ta": "உங்கள் {brand} ஆர்டரை ({item}, ₹{amount}) கூரியர் கொண்டு வந்தபோது பணம் தயாராக இல்லை. ஆன்லைனில் செலுத்த விரும்புகிறீர்களா, அல்லது வேறு நாளில் பணத்திற்காக வரலாமா?"},
    "open_booked": {
        "en": "Your {brand} order ({item}) is already booked for delivery on {when}. Would you like to change it?",
        "hinglish": "Aapka {brand} order ({item}) {when} ke liye pehle se book hai. Kya aap ise badalna chahenge?",
        "hi": "आपका {brand} ऑर्डर ({item}) {when} के लिए पहले से बुक है। क्या आप इसे बदलना चाहेंगे?",
        "ta": "உங்கள் {brand} ஆர்டர் ({item}) {when} டெலிவரிக்கு ஏற்கனவே பதிவாகியுள்ளது. மாற்ற விரும்புகிறீர்களா?"},
    "stop_hint": {
        "en": "Reply STOP if you do not want these messages.", "hinglish": "Aise message nahi chahiye to STOP likhiye.",
        "hi": "ऐसे संदेश नहीं चाहिए तो STOP लिखिए।", "ta": "இந்தச் செய்திகள் வேண்டாம் என்றால் STOP என்று அனுப்புங்கள்."},
    # asking for what is missing
    "ask_day": {
        "en": "Which day should we deliver? We can come from today to {last}, except Sunday.",
        "hinglish": "Kis din deliver karein? Hum aaj se {last} tak aa sakte hain, Sunday ko chhodkar.",
        "hi": "किस दिन डिलीवर करें? हम आज से {last} तक आ सकते हैं, रविवार को छोड़कर।",
        "ta": "எந்த நாளில் டெலிவரி செய்யலாம்? இன்று முதல் {last} வரை வரலாம், ஞாயிறு தவிர."},
    "ask_slot": {
        "en": "What time on {day}: morning, afternoon or evening?", "hinglish": "{day} ko kis time: subah, dopahar ya shaam?",
        "hi": "{day} को किस समय: सुबह, दोपहर या शाम?", "ta": "{day} அன்று எந்த நேரம்: காலை, மதியம் அல்லது மாலை?"},
    "ask_address": {
        "en": "Please send the full address: house number and street, a landmark nearby, and the 6-digit pincode.",
        "hinglish": "Please poora address bhejiye: ghar ka number aur gali, paas ka landmark, aur 6 digit ka pincode.",
        "hi": "कृपया पूरा पता भेजिए: घर का नंबर और गली, पास का लैंडमार्क, और 6 अंकों का पिनकोड।",
        "ta": "முழு முகவரியை அனுப்புங்கள்: வீட்டு எண் மற்றும் தெரு, அருகிலுள்ள அடையாளம், 6 இலக்க பின்கோடு."},
    "ask_line1": {
        "en": "Please send the house or flat number and the street.", "hinglish": "Please ghar ya flat ka number aur gali bhejiye.",
        "hi": "कृपया घर या फ्लैट का नंबर और गली भेजिए।", "ta": "வீடு அல்லது பிளாட் எண்ணையும் தெருவையும் அனுப்புங்கள்."},
    "ask_landmark": {
        "en": "Please send a landmark nearby, such as a shop, school or temple.", "hinglish": "Please paas ka koi landmark bataiye, jaise dukaan, school ya mandir.",
        "hi": "कृपया पास का कोई लैंडमार्क बताइए, जैसे दुकान, स्कूल या मंदिर।", "ta": "அருகிலுள்ள ஒரு அடையாளத்தைச் சொல்லுங்கள், உதாரணமாக கடை, பள்ளி அல்லது கோவில்."},
    "ask_pincode": {
        "en": "Please send the 6-digit pincode.", "hinglish": "Please 6 digit ka pincode bhejiye.",
        "hi": "कृपया 6 अंकों का पिनकोड भेजिए।", "ta": "6 இலக்க பின்கோடை அனுப்புங்கள்."},
    "bad_pincode": {
        "en": "{pincode} is not a valid pincode. It should have 6 digits. Please check and send it again.",
        "hinglish": "{pincode} sahi pincode nahi hai. Isme 6 digit hone chahiye. Please check karke dobara bhejiye.",
        "hi": "{pincode} सही पिनकोड नहीं है। इसमें 6 अंक होने चाहिए। कृपया जाँचकर दोबारा भेजिए।",
        "ta": "{pincode} சரியான பின்கோடு இல்லை. அதில் 6 இலக்கங்கள் இருக்க வேண்டும். சரிபார்த்து மீண்டும் அனுப்புங்கள்."},
    "unserviceable": {
        "en": "We do not deliver to pincode {pincode}. Please check it, or send another pincode where you can receive the parcel.",
        "hinglish": "Hum pincode {pincode} par deliver nahi karte. Please check kijiye, ya koi aur pincode bhejiye jahan aap parcel le sakein.",
        "hi": "हम पिनकोड {pincode} पर डिलीवरी नहीं करते। कृपया जाँच लीजिए, या कोई और पिनकोड भेजिए जहाँ आप पार्सल ले सकें।",
        "ta": "பின்கோடு {pincode} பகுதிக்கு நாங்கள் டெலிவரி செய்வதில்லை. சரிபார்க்கவும், அல்லது பார்சலைப் பெறக்கூடிய வேறு பின்கோடை அனுப்புங்கள்."},
    # dates we cannot do
    "no_sunday": {
        "en": "We do not deliver on Sundays.", "hinglish": "Sunday ko delivery nahi hoti.", "hi": "रविवार को डिलीवरी नहीं होती।", "ta": "ஞாயிற்றுக்கிழமை டெலிவரி இல்லை."},
    "too_far": {
        "en": "We can only book up to {last}.", "hinglish": "Hum sirf {last} tak book kar sakte hain.", "hi": "हम केवल {last} तक बुक कर सकते हैं।", "ta": "{last} வரை மட்டுமே பதிவு செய்ய முடியும்."},
    "too_late": {
        "en": "That time has already passed.", "hinglish": "Woh time nikal chuka hai.", "hi": "वह समय निकल चुका है।", "ta": "அந்த நேரம் கடந்துவிட்டது."},
    # confirming
    "confirm": {
        "en": "Let me confirm:\n{lines}\nIs this correct? Reply YES or tell me what to change.",
        "hinglish": "Confirm kar lete hain:\n{lines}\nKya yeh sahi hai? HAAN likhiye ya bataiye kya badalna hai.",
        "hi": "एक बार पुष्टि कर लें:\n{lines}\nक्या यह सही है? हाँ लिखिए या बताइए क्या बदलना है।",
        "ta": "உறுதிப்படுத்திக் கொள்ளலாம்:\n{lines}\nஇது சரியா? ஆம் என்று அனுப்புங்கள், அல்லது எதை மாற்ற வேண்டும் என்று சொல்லுங்கள்."},
    "line_reattempt": {"en": "• Delivery on {when}", "hinglish": "• Delivery: {when}", "hi": "• डिलीवरी: {when}", "ta": "• டெலிவரி: {when}"},
    "line_address": {
        "en": "• New address: {line1}, near {landmark}, {city} {pincode}", "hinglish": "• Naya address: {line1}, {landmark} ke paas, {city} {pincode}",
        "hi": "• नया पता: {line1}, {landmark} के पास, {city} {pincode}", "ta": "• புதிய முகவரி: {line1}, {landmark} அருகில், {city} {pincode}"},
    "line_prepaid": {
        "en": "• Pay ₹{amount} online instead of cash. We will send a payment link.", "hinglish": "• ₹{amount} cash ki jagah online pay. Hum payment link bhejenge.",
        "hi": "• ₹{amount} नकद की जगह ऑनलाइन भुगतान। हम पेमेंट लिंक भेजेंगे।", "ta": "• ₹{amount} பணத்திற்குப் பதிலாக ஆன்லைனில் செலுத்துதல். கட்டண இணைப்பை அனுப்புவோம்."},
    "line_rto": {
        "en": "• Cancel the delivery and return the parcel to {brand}", "hinglish": "• Delivery cancel karke parcel {brand} ko wapas bhejna",
        "hi": "• डिलीवरी रद्द करके पार्सल {brand} को वापस भेजना", "ta": "• டெலிவரியை ரத்து செய்து பார்சலை {brand} நிறுவனத்திற்குத் திருப்பி அனுப்புதல்"},
    "not_ordered": {
        "en": "Understood. If nobody at home ordered it either, we will send it back.", "hinglish": "Samajh gaye. Agar ghar mein kisi aur ne bhi order nahi kiya, to hum ise wapas bhej denge.",
        "hi": "समझ गए। अगर घर में किसी और ने भी ऑर्डर नहीं किया, तो हम इसे वापस भेज देंगे।", "ta": "புரிந்தது. வீட்டில் வேறு யாரும் ஆர்டர் செய்யவில்லை என்றால், இதைத் திருப்பி அனுப்புவோம்."},
    # results, sent only after the TMS accepted the write
    "done_reattempt": {
        "en": "Done. Your delivery is booked for {when}.", "hinglish": "Ho gaya. Aapki delivery {when} ke liye book ho gayi hai.",
        "hi": "हो गया। आपकी डिलीवरी {when} के लिए बुक हो गई है।", "ta": "முடிந்தது. உங்கள் டெலிவரி {when} நேரத்திற்குப் பதிவாகியுள்ளது."},
    "done_address": {
        "en": "Your address has been updated.", "hinglish": "Aapka address update ho gaya hai.", "hi": "आपका पता अपडेट हो गया है।", "ta": "உங்கள் முகவரி புதுப்பிக்கப்பட்டது."},
    "done_prepaid": {
        "en": "You can pay ₹{amount} online here: {link}", "hinglish": "Aap ₹{amount} yahan online pay kar sakte hain: {link}",
        "hi": "आप ₹{amount} यहाँ ऑनलाइन भुगतान कर सकते हैं: {link}", "ta": "₹{amount} தொகையை இங்கே ஆன்லைனில் செலுத்தலாம்: {link}"},
    "done_rto": {
        "en": "Done. The delivery is cancelled and the parcel will go back to {brand}. Sorry for the trouble.", "hinglish": "Ho gaya. Delivery cancel ho gayi hai aur parcel {brand} ko wapas jayega. Takleef ke liye maaf kijiye.",
        "hi": "हो गया। डिलीवरी रद्द हो गई है और पार्सल {brand} को वापस जाएगा। असुविधा के लिए क्षमा करें।", "ta": "முடிந்தது. டெலிவரி ரத்து செய்யப்பட்டது, பார்சல் {brand} நிறுவனத்திற்குத் திரும்பும். சிரமத்திற்கு மன்னிக்கவும்."},
    "saving": {
        "en": "Noted. Our system is slow right now, so I am still saving this. I will confirm here as soon as it is done.", "hinglish": "Note kar liya. System abhi slow hai, main ise save kar raha hoon. Hote hi yahin confirm karunga.",
        "hi": "नोट कर लिया। सिस्टम अभी धीमा है, इसे सेव किया जा रहा है। होते ही यहीं पुष्टि करेंगे।", "ta": "குறித்துக் கொண்டேன். எங்கள் சிஸ்டம் இப்போது மெதுவாக உள்ளது, சேமித்துக் கொண்டிருக்கிறேன். முடிந்ததும் இங்கேயே உறுதி செய்கிறேன்."},
    "all_set": {
        "en": "You are all set. Message here if anything changes.", "hinglish": "Sab set hai. Kuch badle to yahin message kijiye.", "hi": "सब तय है। कुछ बदले तो यहीं संदेश भेजिए।", "ta": "எல்லாம் தயார். ஏதாவது மாறினால் இங்கேயே செய்தி அனுப்புங்கள்."},
    # changes of course
    "what_change": {
        "en": "No problem. What should I change? You can send a new day and time, a new address, or say \"return it\".", "hinglish": "Koi baat nahi. Kya badalna hai? Naya din aur time, naya address bhejiye, ya \"wapas le jao\" likhiye.",
        "hi": "कोई बात नहीं। क्या बदलना है? नया दिन और समय, नया पता भेजिए, या \"वापस ले जाइए\" लिखिए।", "ta": "பரவாயில்லை. எதை மாற்ற வேண்டும்? புதிய நாள் மற்றும் நேரம், புதிய முகவரி அனுப்புங்கள், அல்லது \"திருப்பி அனுப்புங்கள்\" என்று எழுதுங்கள்."},
    "options": {
        "en": "Should we deliver it again on another day, or return it?", "hinglish": "Kya hum ise kisi aur din dobara laayein, ya wapas bhej dein?",
        "hi": "क्या हम इसे किसी और दिन दोबारा लाएँ, या वापस भेज दें?", "ta": "வேறு நாளில் மீண்டும் கொண்டு வரலாமா, அல்லது திருப்பி அனுப்பலாமா?"},
    "no_promise": {
        "en": "I am not able to offer any discount, refund or free delivery.", "hinglish": "Main koi discount, refund ya free delivery nahi de sakta.",
        "hi": "मैं कोई छूट, रिफंड या मुफ्त डिलीवरी नहीं दे सकता।", "ta": "தள்ளுபடி, பணம் திரும்பப் பெறுதல் அல்லது இலவச டெலிவரி எதையும் என்னால் வழங்க முடியாது."},
    "redirect": {
        "en": "I can only help with your {brand} delivery.", "hinglish": "Main sirf aapki {brand} delivery mein madad kar sakta hoon.",
        "hi": "मैं केवल आपकी {brand} डिलीवरी में मदद कर सकता हूँ।", "ta": "உங்கள் {brand} டெலிவரி தொடர்பாக மட்டுமே என்னால் உதவ முடியும்."},
    "close_politely": {
        "en": "Sorry for the trouble. I will not push this any further. If you need help with the delivery, reply HELP and a person from our team will contact you here.",
        "hinglish": "Takleef ke liye maaf kijiye. Main aapko aur pareshan nahi karunga. Delivery mein madad chahiye to HELP likhiye, hamari team ka koi insaan yahin baat karega.",
        "hi": "असुविधा के लिए क्षमा करें। हम आपको और परेशान नहीं करेंगे। डिलीवरी में मदद चाहिए तो HELP लिखिए, हमारी टीम का कोई व्यक्ति यहीं बात करेगा।",
        "ta": "சிரமத்திற்கு மன்னிக்கவும். இனி உங்களைத் தொந்தரவு செய்ய மாட்டோம். டெலிவரிக்கு உதவி தேவைப்பட்டால் HELP என்று அனுப்புங்கள், எங்கள் குழுவில் ஒருவர் இங்கே பேசுவார்."},
    "opted_out": {
        "en": "You will not get any more messages from us about this.", "hinglish": "Ab aapko hamari taraf se koi message nahi aayega.", "hi": "अब आपको हमारी ओर से कोई संदेश नहीं आएगा।", "ta": "இனி எங்களிடமிருந்து உங்களுக்கு எந்தச் செய்தியும் வராது."},
    "handoff": {
        "en": "I am passing this to a person on our delivery team. They will reply here.", "hinglish": "Main yeh hamari delivery team ko de raha hoon. Woh yahin reply karenge.",
        "hi": "मैं यह हमारी डिलीवरी टीम को दे रहा हूँ। वे यहीं जवाब देंगे।", "ta": "இதை எங்கள் டெலிவரி குழுவிடம் ஒப்படைக்கிறேன். அவர்கள் இங்கேயே பதிலளிப்பார்கள்."},
    "reminder": {
        "en": "A quick reminder about your {brand} order. Tell us when to deliver, or reply HELP to reach our team. We will not remind you again.",
        "hinglish": "Aapke {brand} order ke baare mein ek reminder. Bataiye kab deliver karein, ya team se baat ke liye HELP likhiye. Hum dobara reminder nahi bhejenge.",
        "hi": "आपके {brand} ऑर्डर के बारे में एक रिमाइंडर। बताइए कब डिलीवर करें, या टीम से बात के लिए HELP लिखिए। हम दोबारा रिमाइंडर नहीं भेजेंगे।",
        "ta": "உங்கள் {brand} ஆர்டர் பற்றிய ஒரு நினைவூட்டல். எப்போது டெலிவரி செய்யலாம் என்று சொல்லுங்கள், அல்லது எங்கள் குழுவுடன் பேச HELP என்று அனுப்புங்கள். மீண்டும் நினைவூட்ட மாட்டோம்."},
    # facts we know from the shipment record
    "ans_who": {
        "en": "I am the automated delivery assistant of Dellivery, the courier for your {brand} order.", "hinglish": "Main Dellivery ka automated delivery assistant hoon. Aapka {brand} order hum deliver karte hain.",
        "hi": "मैं Dellivery का ऑटोमेटेड डिलीवरी असिस्टेंट हूँ। आपका {brand} ऑर्डर हम डिलीवर करते हैं।", "ta": "நான் Dellivery நிறுவனத்தின் தானியங்கி டெலிவரி உதவியாளர். உங்கள் {brand} ஆர்டரை நாங்கள் டெலிவரி செய்கிறோம்."},
    "ans_item": {"en": "It is {item} from {brand}.", "hinglish": "Yeh {brand} ka {item} hai.", "hi": "यह {brand} का {item} है।", "ta": "இது {brand} நிறுவனத்தின் {item}."},
    "ans_amount": {"en": "The amount to pay is ₹{amount}.", "hinglish": "Aapko ₹{amount} dena hai.", "hi": "आपको ₹{amount} देना है।", "ta": "செலுத்த வேண்டிய தொகை ₹{amount}."},
    "ans_status": {
        "en": "The last delivery attempt failed, and the parcel is with our courier team.", "hinglish": "Pichli delivery ki koshish safal nahi hui, parcel hamari courier team ke paas hai.",
        "hi": "पिछली बार डिलीवरी नहीं हो पाई, पार्सल हमारी कूरियर टीम के पास है।", "ta": "கடந்த டெலிவரி முயற்சி வெற்றி பெறவில்லை, பார்சல் எங்கள் கூரியர் குழுவிடம் உள்ளது."},
    # the voice call
    "call_menu": {
        "en": "Hello, this is Dellivery about your {brand} order. For delivery tomorrow morning press 1, tomorrow afternoon press 2, tomorrow evening press 3. To return the parcel press 5. To talk to our team press 0. To stop calls and messages press 9.",
        "hinglish": "Namaste, Dellivery se aapke {brand} order ke baare mein call hai. Kal subah delivery ke liye 1 dabaiye, kal dopahar ke liye 2, kal shaam ke liye 3. Parcel wapas karne ke liye 5. Team se baat ke liye 0. Call aur message band karne ke liye 9.",
        "hi": "नमस्ते, Dellivery से आपके {brand} ऑर्डर के बारे में कॉल है। कल सुबह डिलीवरी के लिए 1 दबाइए, कल दोपहर के लिए 2, कल शाम के लिए 3। पार्सल वापस करने के लिए 5। टीम से बात के लिए 0। कॉल और संदेश बंद करने के लिए 9।",
        "ta": "வணக்கம், உங்கள் {brand} ஆர்டர் பற்றி Dellivery-இலிருந்து அழைக்கிறோம். நாளை காலை டெலிவரிக்கு 1, நாளை மதியம் 2, நாளை மாலை 3 அழுத்துங்கள். பார்சலைத் திருப்பி அனுப்ப 5. எங்கள் குழுவுடன் பேச 0. அழைப்புகளையும் செய்திகளையும் நிறுத்த 9."},
    "call_confirm": {
        "en": "Press 1 for yes, 2 for no.", "hinglish": "Haan ke liye 1, nahi ke liye 2 dabaiye.", "hi": "हाँ के लिए 1, नहीं के लिए 2 दबाइए।", "ta": "ஆம் என்றால் 1, இல்லை என்றால் 2 அழுத்துங்கள்."},
}

GREETING = {
    "warm": {"en": "Hi {name} 👋", "hinglish": "Hi {name} 👋", "hi": "नमस्ते {name} जी 👋", "ta": "வணக்கம் {name} 👋"},
    "formal": {"en": "Dear {name},", "hinglish": "Namaste {name} ji,", "hi": "नमस्ते {name} जी,", "ta": "வணக்கம் {name},"},
}
SLOT = {
    "en": {"morning": "morning", "afternoon": "afternoon", "evening": "evening"},
    "hinglish": {"morning": "subah", "afternoon": "dopahar", "evening": "shaam"},
    "hi": {"morning": "सुबह", "afternoon": "दोपहर", "evening": "शाम"},
    "ta": {"morning": "காலை", "afternoon": "மதியம்", "evening": "மாலை"},
}
WEEKDAY = {
    "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    "hi": ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"],
    "ta": ["திங்கள்", "செவ்வாய்", "புதன்", "வியாழன்", "வெள்ளி", "சனி", "ஞாயிறு"],
}
WEEKDAY["hinglish"] = WEEKDAY["en"]
MONTH = {
    "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    "hi": ["जनवरी", "फरवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"],
    "ta": ["ஜனவரி", "பிப்ரவரி", "மார்ச்", "ஏப்ரல்", "மே", "ஜூன்", "ஜூலை", "ஆகஸ்ட்", "செப்டம்பர்", "அக்டோபர்", "நவம்பர்", "டிசம்பர்"],
}
MONTH["hinglish"] = MONTH["en"]
NEAR = {"en": ["today", "tomorrow"], "hinglish": ["aaj", "kal"], "hi": ["आज", "कल"], "ta": ["இன்று", "நாளை"]}


def day_text(day: date, lang: str, today: date) -> str:
    plain = f"{WEEKDAY[lang][day.weekday()]} {day.day} {MONTH[lang][day.month - 1]}"
    gap = (day - today).days
    return f"{NEAR[lang][gap]} ({plain})" if gap in (0, 1) else plain


def when_text(day: date, slot: str, lang: str, today: date) -> str:
    return f"{day_text(day, lang, today)}, {SLOT[lang][slot]}"


def say(key: str, lang: str, **values) -> str:
    return T[key][lang].format(**values)
