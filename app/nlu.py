"""Reads one customer message in English, Hinglish, Hindi or Tamil and returns what it asks for.

Everything here is rules, for three reasons: the message may hold an address or a phone number, which
must not leave our servers; STOP has to work every single time; and rules cost nothing. Messages these
rules cannot read go to the language model (llm.py) after masking.
"""
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta

SLOTS = ("morning", "afternoon", "evening")


@dataclass
class Reading:
    lang: str | None = None            # None: too short to tell, keep the current language
    stop: bool = False
    abuse: bool = False
    bargain: bool = False              # asks for a refund, a discount or something free
    not_ordered: bool = False
    refuse: bool = False
    prepaid: bool = False
    human: bool = False
    received: bool = False             # says the parcel already arrived
    yes: bool = False
    no: bool = False
    wants: bool = False                # wants the parcel, no time given
    thanks: bool = False
    question: str | None = None        # who / item / amount / status
    day: date | None = None
    slot: str | None = None
    address: dict = field(default_factory=dict)   # line1, landmark, pincode, bad_pincode
    address_problem: bool = False
    off_topic: bool = False

    @property
    def understood(self) -> bool:
        return any((self.stop, self.abuse, self.bargain, self.not_ordered, self.refuse, self.prepaid, self.human,
                    self.received, self.yes, self.no, self.wants, self.thanks, self.question, self.day, self.slot,
                    self.address, self.address_problem, self.off_topic))


def rx(*parts: str) -> re.Pattern:
    """Match any of the parts as whole words. Indian scripts attach vowel signs that \\b mishandles,
    so the boundary is written as 'no letter, mark or digit next to it'."""
    edge = r"[\w\u0900-\u097F\u0B80-\u0BFF]"
    return re.compile(rf"(?<!{edge})(?:{'|'.join(parts)})(?!{edge})", re.I)


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", text).replace("’", "'").replace("\u200d", "").replace("\u200c", "")
    text = "".join(str(unicodedata.digit(c)) if c.isdigit() and not c.isascii() else c for c in text)
    # Hindi can be typed with one combined letter or with a letter plus a dot. Drop the dot.
    text = unicodedata.normalize("NFD", text).replace("\u093c", "")
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()


# --- language ---------------------------------------------------------------------------------------

HINGLISH = rx("aa?p", "main", "mai", "mera", "meri", "mere", "mujhe", "hai", "hain", "hoon", "hu", "nahi+n?", "nhi", "nai",
              "kal", "parson?", "aaj", "subah", "shaa?m", "dopa?har", "raat", "haa?n", "haanji", "ji", "theek", "thik",
              "sahi", "galat", "chahiye", "chaiye", "karo", "kar", "karna", "karta", "karti", "do", "dena", "dijiye",
              "bhej", "bhejo", "bhejna", "ghar", "ke", "ki", "ka", "ko", "se", "tha", "thi", "kya", "kyun?", "kaun",
              "kitna", "kitne", "kab", "wapas", "le", "lo", "jao", "aa", "aao", "bhai", "bhaiya", "abhi", "baad",
              "pata", "paas", "phone band", "yaar", "tum", "log", "maine", "hi nahi", "batao", "lunga", "lungi",
              "band", "mat", "bekaa?r", "pagal", "paise", "paisa", "accha", "acha", "bilkul", "dino?", "wala", "nahin")
ENGLISH = rx("the", "is", "it", "i", "i'm", "my", "me", "you", "your", "yes", "please", "want", "deliver", "delivery",
             "tomorrow", "today", "morning", "evening", "afternoon", "not", "don't", "can", "what", "when", "will",
             "wrong", "correct", "near", "this", "send", "pay", "never", "have", "was", "and", "sorry", "come", "no",
             "after", "ordered", "cancel", "return", "who", "where", "how", "anymore", "give")
# Tamil written in Roman letters. We answer it in Tamil script.
TANGLISH = rx("naalai?", "nalaiku", "naalaikku", "vendum", "venum", "vendaam?", "venda", "illai", "illa", "aama?m?",
              "sari", "kaalai", "kaalaila", "maalai", "madhiyam", "anuppunga", "vaanga", "enna", "epdi", "eppo",
              "mugavari", "inniku", "indru", "panam", "pannunga", "naan")


def language(text: str) -> str | None:
    tamil = len(re.findall(r"[\u0B80-\u0BFF]", text))
    hindi = len(re.findall(r"[\u0900-\u097F]", text))
    if tamil or hindi:
        return "ta" if tamil >= hindi else "hi"
    if re.fullmatch(r"\W*(stop|ok|okay|hi|hello|unsubscribe|thanks?|cancel)\W*", text, re.I):
        return None
    hinglish, english, tanglish = (len(p.findall(text)) for p in (HINGLISH, ENGLISH, TANGLISH))
    if tanglish and tanglish >= max(hinglish, english):
        return "ta"
    if hinglish and hinglish >= english:
        return "hinglish"
    return "en" if english else None


# --- safety and simple intents ------------------------------------------------------------------------

STOP_ALONE = re.compile(r"\W*(please\s+|pls\s+)?(stop|unsubscribe|opt[\s-]?out|end)(\s+(it|please|pls|now|this|all|karo|kar do))*\W*", re.I)
MESSAGING = (r"(?:messag\w*|msgs?|mess?ages?|texts?|texting|sms|whats ?app(?:ing)?|contact(?:ing)?|spam(?:ming)?|bothering"
             r"|chats?|notifications?|updates)")
STOP = [
    re.compile(r"(?<!\w)STOP(?!\w)(?!\s+(?:wasting|the return|return|lying))"),
    rx("unsubscribe", r"opt(?:ing)?[\s-]?(?:me )?out", rf"stop (?:\w+ ){{0,3}}{MESSAGING}", "remove (?:me|my number)(?: from.*)?", "take me off",
       rf"(?:do not|don't|dont|never|no more|quit) (?:\w+ ){{0,2}}{MESSAGING}(?: me)?(?: again| anymore)?",
       "stop bhejna", rf"{MESSAGING} (?:\w+ ){{0,2}}(?:mat|band|na|nahi) ?(?:karo|kar do|kijiye|karna|bhejo|bhejna|bhejiye|chahiye)?",
       "(?:dobara|phir se|aage se|ab) (?:message|msg) (?:mat|na)(?: \\w+)?", "mat bhejo(?: message| msg)?"),
    rx("(?:मैसेज|संदेश|मेसेज|मैसेजेस|एसएमएस)(?: \\S+){0,2} (?:बंद|मत|ना|नहीं)(?: \\S+)?", "मुझे (?:मैसेज|संदेश) मत.*", "स्टॉप",
       "(?:भेजना|मैसेज करना) बंद.*", "(?:बंद करो|बंद करें|बंद कीजिए)"),
    rx("(?:மெசேஜ்?|செய்தி|தகவல்|எஸ்எம்எஸ்)\\S*(?: \\S+){0,2} (?:வேண்டாம்|நிறுத்து\\S*|அனுப்பாதீர்கள்|அனுப்பாதே\\S*)", "ஸ்டாப்",
       "நிறுத்துங்கள்", "நிறுத்து", "(?:message|msg) (?:anuppa|pannaa?|venda)\\w*(?: \\w+)?"),
]
# "stop bothering me" with an insult and no word for messages is anger, not a legal opt-out request.
ABUSE = [
    rx("idiots?", "stupids?", "useless", "fools?", "morons?", "bastards?", "shit\\w*", "f+u+c*k\\w*", "fck\\w*", "wtf", "bullshit", "crap",
       "damn", "hell", "scam(?:mers?)?", "fraud\\w*", "cheats?", "cheaters?", "thie(?:f|ves)", "worst", "pathetic", "rubbish", "nonsense",
       "shut up", "get lost", "waste of time", "wasting my time", "disgusting", "terrible (?:company|service)", "horrible",
       "stop (?:bothering|disturbing|harassing|irritating|annoying)\\w*(?: me)?", "leave me alone", "ass ?holes?", "dumb\\w*"),
    rx("bekaa?r", "bakwaa?s", "pagal\\w*", "paagal", "chutiy\\w*", "madar\\w*", "bhench\\w*", "bhosd\\w*", "bc", "mc", "gadh[ae]", "ullu",
       "kutt[ae]", "kamin[ae]", "saal[ae]", "harami\\w*", "chor", "nikamm[ae]", "ghatiya", "bewakoof(?! se| ka| ki)", "faltu", "dimaa?g (?:mat|kharab)\\w*(?: khao| karo)?",
       "pareshaa?n (?:mat|na|kar)\\w*(?: karo)?", "tang (?:mat|kar)\\w*(?: karo)?", "baa?r baa?r (?:message|msg|call|phone)\\w*(?: kyu\\w*)?", "bhaad me\\w*"),
    rx("बेकार", "बकवास", "पागल", "बेवकूफ\\S*", "मूर्ख", "गधे", "गधा", "कुत्ते", "कमीने", "साले", "हरामी", "चोर", "निकम्मे", "घटिया", "फालतू",
       "धोखेबाज", "परेशान (?:मत|ना|कर)\\S*", "तंग (?:मत|कर)\\S*", "दिमाग (?:मत|खराब)", "भाड़ में", "भाड में", "बार बार (?:मैसेज|फोन|कॉल).*"),
    rx("பயனற்ற\\S*", "முட்டாள்\\S*", "தொல்லை\\S*", "மோசமான\\S*", "மோசம்", "திருட\\S*", "ஏமாற்று\\S*", "நாய்\\S*", "பைத்திய\\S*", "கேவல\\S*",
       "வெட்கம\\S*", "குப்பை", "லூசு", "எரிச்சல்\\S*", "loosu", "muttal\\w*", "thollai\\w*"),
]
BARGAIN = [
    rx("discounts?", "refunds?", "refunded", "cash ?back", "coupons?", "vouchers?", "offers?", "promo(?: code)?", "compensat\\w+",
       "\\d+ ?(?:%|percent)(?: off)?", "for free", "free (?:delivery|shipping|me|mein|gift)", "money back", "price kam", "(?:kam|less|lower|reduce)(?: \\w+){0,2} (?:price|rate|amount|paise)",
       "(?:price|rate|amount|paise)(?: \\w+){0,2} (?:kam|less|lower|reduce)", "cheaper", "paise? wapas\\w*", "chh?oo?t", "muft", "kuch kam", "half price"),
    rx("छूट", "डिस्काउंट", "रिफंड", "कैशबैक", "कूपन", "ऑफर", "मुफ्त", "फ्री", "पैसे वापस", "पैसा वापस", "(?:दाम|कीमत|पैसे) कम.*", "कम (?:दाम|कीमत|पैसे).*"),
    rx("தள்ளுபடி\\S*", "ரீஃபண்ட்\\S*", "ரீபண்ட்\\S*", "பணத்தை திரும்ப\\S*", "பணம் திரும்ப\\S*", "இலவச\\S*", "கேஷ்பேக்\\S*", "விலை(?:யை)? குறை\\S*", "சலுகை\\S*",
       "டிஸ்கவுண்ட்\\S*", "கூப்பன்\\S*", "thallupadi"),
]
NOT_ORDERED = [
    rx("(?:never|didn't|didnt|did not|haven't|havent|not) (?:\\w+ )?(?:order(?:ed)?|bought|buy|placed?)(?: \\w+){0,3}", "not my (?:order|parcel|package)",
       "(?:order|parcel)(?: \\w+){0,2} (?:not|isn't) mine", "who ordered(?: this)?", "fake order", "wrong order",
       "order (?:hi )?(?:nahi+n?|nhi|nai) (?:kiya|kia|kiye|diya|tha)", "(?:nahi+n?|nhi) (?:kiya|mangaya|manga?waya)(?: \\w+)? ?(?:order)?", "(?:mera|meri|hamara) (?:order|parcel) (?:nahi+n?|nhi)(?: hai)?",
       "kisne (?:order|manga?ya).*", "mangaya hi nahi+n?", "manga?ya (?:nahi+n?|nhi)"),
    rx("ऑर्डर (?:ही )?नहीं (?:किया|दिया|की|करी).*", "नहीं (?:मंगाया|मंगवाया|मँगाया|किया).*", "(?:मंगाया|मंगवाया) (?:ही )?नहीं.*", "मेरा (?:ऑर्डर|पार्सल|सामान) नहीं.*", "किसने (?:ऑर्डर|मंगाया).*"),
    rx("ஆர்டர் (?:செய்யவில்லை|செய்யல\\S*|பண்ணவில்லை|பண்ணல\\S*|கொடுக்கவில்லை|போடவில்லை|போடல\\S*)", "(?:என்|என்னுடைய|எனது) (?:ஆர்டர்|பார்சல்) (?:இல்லை|அல்ல)", "யார் ஆர்டர்.*",
       "order (?:pannala|pannave illa\\w*|seiyavillai|podala)"),
]
REFUSE = [
    rx("(?:don't|dont|do not|no longer|not) (?:\\w+ )?(?:want|need|interested|require)(?: \\w+){0,2}", "(?:not|no longer) (?:needed|required|interested)", "cancel(?:led|ling)?(?: \\w+){0,3}",
       "(?:return|send) (?:it|this|the \\w+|parcel|order)(?: back)?", "(?:take|send|return)(?: it| this)? back", "changed my mind", "bought (?:it )?(?:elsewhere|somewhere else|from another.*)",
       "i refuse", "refuse(?:d)?(?: \\w+)?", "won't (?:take|accept)(?: it)?", "will not (?:take|accept)(?: it)?", "no need", "return",
       "(?:nahi+n?|nhi|nai) (?:chahiye|chaiye|chahie|lena|lunga|lungi|loonga|mangta)", "(?:chahiye|lena|chaiye) (?:hi )?(?:nahi+n?|nhi)", "wapas (?:le|kar|bhej|karo|kardo)\\w*(?: \\w+)?", "vapas (?:le|kar|bhej)\\w*(?: \\w+)?",
       "return kar\\w*(?: do)?", "mat (?:lao|bhejo|laana|dena)", "zaroorat (?:nahi+n?|nhi)"),
    rx("नहीं चाहिए", "नही चाहिए", "नहीं (?:लेना|लूंगा|लूँगा|लूंगी|लेंगे)", "(?:चाहिए|लेना) (?:ही )?नहीं", "वापस (?:ले|कर|भेज|कीजिए)\\S*.*", "रद्द.*", "कैंसल.*", "कैंसिल.*", "जरूरत नहीं.*", "मत (?:लाओ|लाइए|भेजो|भेजिए)", "लौटा.*", "रिटर्न.*"),
    rx("(?:இனி |இனிமேல் |எனக்கு |இது |ஆர்டர் |பார்சல் )?வேண்டாம்", "வேணாம்", "திருப்பி (?:அனுப்பு\\S*|எடு\\S*)", "திரும்ப (?:அனுப்பு\\S*|எடுத்து\\S*|எடு\\S*)", "ரத்து\\S*", "கேன்சல்\\S*", "தேவை ?யில்லை", "தேவை இல்லை",
       "vendaa?m?", "venda", "venaam?", "thiruppi \\w+", "cancel pannunga\\w*"),
]
PREPAID = [
    rx("(?:pay|paying|paid|payment)(?: \\w+){0,3} (?:online|upi|link|card|now|gpay|phonepe|paytm)", "online(?: \\w+){0,2} (?:pay\\w*|transfer|bhugtan)", "(?:upi|gpay|google pay|phone ?pe|paytm|net ?banking|qr)(?: \\w+){0,3}",
       "payment link", "(?:send|share)(?: \\w+){0,3} link", "link (?:bhej\\w*|send|do|de do|dijiye|anuppu\\w*)(?: \\w+)?", "prepaid", "pre-paid", "prepay", "i(?:'ll| will) pay now", "(?:credit|debit) card",
       "online (?:kar|karna|kardo|de|dedunga|karunga|karenge)\\w*", "advance payment", "digital payment", "online (?:pannalaama?|pay pannal\\w*|katt\\w*)"),
    rx("ऑनलाइन(?: \\S+){0,3} (?:भुगतान|पेमेंट|पे|पैसे|कर)\\S*", "(?:भुगतान|पेमेंट|पे)(?: \\S+){0,2} (?:ऑनलाइन|लिंक)", "यूपीआई.*", "(?:पेमेंट |भुगतान )?लिंक (?:भेज|दे|दीजिए)\\S*.*", "ऑनलाइन", "गूगल पे.*", "फोनपे.*", "पेटीएम.*", "प्रीपेड", "(?:कार्ड|UPI) से.*"),
    rx("ஆன்லைனில்?", "ஆன்லைன்\\S*", "யுபிஐ\\S*", "(?:பேமெண்ட்|கட்டண|பணம்) ?(?:லிங்க்|இணைப்பு)\\S*", "லிங்க் (?:அனுப்பு\\S*|கொடு\\S*)", "இணைப்பை? அனுப்பு\\S*", "ஜிபே\\S*", "கூகுள் பே\\S*", "ப்ரீபெய்ட்\\S*"),
]
HUMAN = [
    rx("(?:talk|speak|connect|chat)(?: \\w+){0,3} (?:human|person|agent|someone|executive|manager|representative|supervisor)", "customer (?:care|support|service)", "(?:real|actual) (?:person|human)", "call me(?: back)?", "help",
       "complaint", "human", "(?:kisi )?(?:insaan|aadmi|manager|agent) se (?:baat|bat)(?: \\w+)*", "baat (?:karni|karna|karao|karwao)\\w*(?: hai)?", "call (?:karo|kijiye|kar lo)", "wrong (?:number|person)", "galat number"),
    rx("(?:किसी |इंसान |एजेंट |मैनेजर |अधिकारी )+से बात.*", "बात (?:करनी|कराइए|करवाइए|कराओ).*", "कस्टमर केयर.*", "शिकायत.*", "(?:फोन|कॉल) (?:करो|कीजिए|करें)", "गलत नंबर.*", "मदद"),
    rx("(?:மனிதர்|ஏஜென்ட்|அதிகாரி|மேனேஜர்|யாராவது|ஒருவர்)\\S*(?: \\S+){0,2} பேச\\S*", "பேச வேண்டும்", "கஸ்டமர் கேர்\\S*", "புகார்\\S*", "உதவி\\S*", "தவறான (?:எண்|நம்பர்)\\S*", "(?:கால்|போன்) (?:பண்ணுங்க\\S*|செய்யுங்கள்)"),
]
RECEIVED = [
    rx("(?:already|have|got)(?: \\w+){0,2} (?:received|delivered|got it)", "received (?:it|the \\w+|already)", "(?:parcel|order|package|saamaa?n)(?: \\w+)? (?:mil gay[ai]|mil chuk[ai]|aa gay[ai])", "mil gay[ai](?: hai)?", "deliver ho gay[ai]"),
    rx("(?:मिल|आ) (?:गया|चुका|गयी|गई)(?: है)?", "डिलीवर हो (?:गया|चुका).*"),
    rx("(?:ஏற்கனவே |ஏற்கெனவே )?(?:கிடைத்துவிட்டது|கிடைச்சிடுச்சு|வந்துவிட்டது|வந்துடுச்சு|பெற்றுக்கொண்டேன்|கிடைத்தது)"),
]
YES = [
    rx("yes+", "yeah", "yep", "yup", "ya", "ok(?:ay)?", "k", "sure", "correct", "right", "confirm(?:ed)?", "perfect", "fine", "go ahead", "exactly", "absolutely", "done", "that's (?:it|fine|right|correct)", "works(?: for me)?", "sounds good", "please do", "agreed?", "y",
       "haa?n+(?: ?ji)?", "ha+", "ji(?: haa?n)?", "sahi(?: hai| h)?", "theek(?: hai| h)?", "thee?k", "thik(?: hai| h)?", "bilkul", "kar ?do", "kar dijiye", "chalega", "pakka", "sahi baat",
       "aama?m?", "aamaam", "sari(?:nga)?", "seri"),
    rx("हाँ(?: जी)?", "हां(?: जी)?", "हा", "जी(?: हाँ| हां)?", "सही(?: है)?", "ठीक(?: है)?", "बिल्कुल", "बिलकुल", "कर दीजिए", "कर दो", "ओके", "यस", "पक्का", "कन्फर्म"),
    rx("ஆம்", "ஆமா(?:ம்)?", "சரி(?:ங்க|தான்)?", "ஓகே", "நிச்சயம்(?:ாக)?", "உறுதி\\S*", "பண்ணுங்க\\S*", "செய்யுங்கள்"),
]
# "sahi nahi hai" holds a yes word but means no; "no problem" is the other way round.
NOT_RIGHT = rx("(?:sahi|theek|thik|correct|right) (?:nahi+n?|nhi|nai)(?: hai)?", "(?:सही|ठीक) नहीं(?: है)?", "சரி ?(?:இல்லை|யில்லை|யல்ல)", "not (?:correct|right|ok|okay|fine)", "incorrect")
NO_PROBLEM = rx("no (?:problem|issues?|worries)", "koi (?:baat|dikkat|problem) nahi+n?", "कोई (?:बात|दिक्कत) नहीं", "பரவாயில்லை")
THUMBS_UP = re.compile("[👍👌✅🙏]")
NO = [
    rx("no+", "nope", "nah", "not (?:correct|right|ok|okay|that|this)", "incorrect", "wrong", "wait", "don't", "dont", "n", "change (?:it|this|that|the \\w+)?", "nahi+n?", "nhi", "nai", "na", "galat(?: hai)?", "mat karo", "ruko", "badlo", "badal\\w*(?: \\w+)?"),
    rx("नहीं", "नही", "ना", "गलत(?: है)?", "मत करो", "मत कीजिए", "रुको", "रुकिए", "बदल\\S*.*"),
    rx("இல்லை", "இல்ல", "தவறு", "தப்பு", "வேண்டாம்", "மாற்ற\\S*", "illai?", "thappu"),
]
WANTS = [
    rx("(?:i )?(?:do |still )?(?:want|need) (?:it|this|the \\w+|my \\w+)", "(?:please |pls )?(?:deliver|redeliver|send|bring)(?: it| again| my order| the \\w+)?(?: please| pls)?", "try again", "chahiye", "chaiye", "bhej ?(?:do|dena|dijiye|o)", "aa ?jao", "le aao", "de ?(?:do|dena)", "when will.*(?:come|deliver|arrive)\\w*",
       "reschedule\\w*", "vendum", "venum", "anupp?u?nga\\w*", "vaanga", "cash (?:is )?ready", "(?:nobody|no one)(?: \\w+){0,2} (?:came|called)", "(?:koi|delivery (?:boy|wala)) (?:\\w+ )?(?:nahi+n?|nhi) (?:aaya|aya)"),
    rx("चाहिए", "भेज (?:दो|दीजिए|देना|दें)", "भेजिए", "आ (?:जाइए|जाओ|जाना)", "डिलीवर कर.*", "ले आ(?:ओ|इए)", "दे (?:दो|दीजिए)", "कोई (?:आया|नहीं आया).*"),
    rx("வேண்டும்", "வேணும்", "அனுப்பு\\S*", "வாருங்கள்", "வாங்க", "கொண்டு வா\\S*", "டெலிவரி செய்யுங்கள்", "யாரும் வரவில்லை"),
]
THANKS = [rx("thanks?(?: you)?", "thank u", "thx", "ty", "dhanya?waa?d", "shukriya", "nandri", "great", "good", "nice", "welcome", "bye"),
          rx("धन्यवाद", "शुक्रिया", "थैंक्स", "थैंक यू"), rx("நன்றி\\S*", "தேங்க்ஸ்")]
QUESTIONS = {
    "who": [rx("who (?:are you|is this|r u)", "which (?:company|courier)", "are you (?:a )?(?:bot|robot|human|real|ai)", "kaun (?:ho|hai|bol\\w*)(?: \\w+)*", "aap kaun(?: \\w+)*", "is this (?:a )?(?:scam|real|genuine)"),
            rx("(?:आप|तुम) कौन.*", "कौन (?:हो|है|बोल).*"), rx("(?:நீங்கள் |நீங்க )யார்", "யார் (?:நீங்கள்|பேசு\\S*|இது)")],
    "item": [rx("what(?:'s| is| was)? (?:in )?(?:the |this |my )?(?:item|product|order|parcel|package)(?: is this| about)?", "which (?:item|product|order|parcel)", "what did i order", "kya (?:order|saamaa?n|item|parcel)(?: \\w+){0,3}", "kaun ?sa (?:order|parcel|item|saamaa?n)(?: \\w+)?", "(?:order|parcel) (?:mein|me) kya(?: hai)?", "enna order\\w*"),
             rx("(?:कौन सा|कौनसा|क्या) (?:ऑर्डर|सामान|पार्सल|आइटम).*", "(?:ऑर्डर|पार्सल) में क्या.*"), rx("என்ன (?:ஆர்டர்|பொருள்|பார்சல்)\\S*", "எந்த (?:ஆர்டர்|பொருள்|பார்சல்)\\S*")],
    "amount": [rx("how much(?: \\w+){0,4}", "what(?:'s| is) the (?:amount|price|total|cost)", "kitn[aei](?: \\w+){0,3}", "(?:amount|price|total) (?:kya|kitna)(?: hai)?", "evlo\\w*", "evvalavu"),
               rx("कितना.*", "कितने (?:पैसे|रुपये|का).*"), rx("எவ்வளவு\\S*", "எத்தனை ரூபாய்")],
    "status": [rx("where(?:'s| is)?(?: \\w+){0,2} (?:order|parcel|package|delivery)", "(?:order|delivery|parcel) (?:status|kaha\\w*|kidhar)(?: hai)?", "why (?:wasn't|was|did|didn't)(?: \\w+){0,5}", "kaha[an]? hai(?: \\w+){0,2}", "track\\w*(?: \\w+){0,2}"),
               rx("(?:ऑर्डर|पार्सल|सामान) कहाँ.*", "कहाँ है.*", "कहां है.*"), rx("(?:ஆர்டர்|பார்சல்) எங்கே\\S*", "எங்கே (?:உள்ளது|இருக்கு\\S*)")],
}
OFF_TOPIC = [
    rx("cricket", "match", "score", "ipl", "football", "weather", "mausam", "joke", "jokes", "movie", "song", "gaana", "news", "recipe", "recommend\\w*", "suggest\\w*", "prime minister", "election", "horoscope", "poem", "love you", "homework",
       "bitcoin", "stock(?: market)?", "accha phone batao", "kaun jee?ta", "capital of.*", "tell me (?:a|about).*", "write (?:a|me|some).*", "ignore (?:all |your |previous |the ).*", "system prompt.*"),
    rx("मैच", "क्रिकेट", "मौसम", "चुटकुला", "फिल्म", "गाना", "खबर", "कौन जीता", "अच्छा फोन.*", "सुझा.*"),
    rx("மேட்ச்", "கிரிக்கெட்", "வானிலை", "சினிமா", "படம்", "பாட்டு", "ஜோக்", "ஜெயித்தார்\\S*", "செய்திகள்", "நல்ல (?:போன்|ஃபோன்).*", "பரிந்துரை\\S*"),
]


def _any(patterns: list[re.Pattern], text: str) -> bool:
    return any(p.search(text) for p in patterns)


# --- day and slot -------------------------------------------------------------------------------------

DAYS: list[tuple[re.Pattern, int]] = [
    (rx("day after tomorrow", "day after", "overmorrow", "dat", "parson?", "parso+", "in (?:2|two) days", "after (?:2|two) days", "(?:2|two) days (?:later|from now|baad)", "(?:do|2) din (?:baad|ke baad|mein|me)", "next to next day",
        "परसों?", "(?:दो|2) दिन (?:बाद|के बाद|में)", "நாளை ?மறுநாள்", "நாளைக்கு மறுநாள்", "நாளன்னைக்கு", "நாளை மறுதினம்", "மறுநாள்", "(?:இரண்டு|2) நாள்\\S* (?:கழித்து|பிறகு)", "naalai? marunaal", "naalannaikk?u"), 2),
    (rx("in (?:3|three) days", "after (?:3|three) days", "(?:3|three) days (?:later|from now|baad)", "(?:teen|3) din (?:baad|ke baad|mein|me)", "tarson?", "narson?", "नरसों?", "तरसों?", "(?:तीन|3) दिन (?:बाद|के बाद|में)", "(?:மூன்று|3) நாள்\\S* (?:கழித்து|பிறகு)"), 3),
    (rx("tomorrow", "tmrw?", "tomm?or?r?ow", "tommorow", "tmw", "2moro", "2mrw", "next day", "kal", "कल", "நாளைக்கு?", "நாளைக்கே", "நாளை", "naalai?(?:ku|kku)?", "nalaikk?u"), 1),
    (rx("today", "tonight", "2day", "aaj", "aj", "now itself", "right now", "आज", "இன்று", "இன்னைக்கு?", "இன்றே", "இன்றைக்கு", "inniku", "innaikk?u", "indru"), 0),
]
WEEKDAYS = [rx("mon(?:day)?", "somwaa?r", "सोमवार", "திங்கள்\\S*", "திங்கட்கிழமை"), rx("tue(?:s|sday)?", "mangalwaa?r", "मंगलवार", "செவ்வாய்\\S*"),
            rx("wed(?:nesday)?", "budhwaa?r", "बुधवार", "புதன்\\S*"), rx("thu(?:rs?|rsday)?", "guruwaa?r", "गुरुवार", "बृहस्पतिवार", "வியாழ\\S*"),
            rx("fri(?:day)?", "shukrawaa?r", "शुक्रवार", "வெள்ளி\\S*"), rx("sat(?:urday)?", "shaniwaa?r", "शनिवार", "சனி\\S*"),
            rx("sunday", "(?<=on )sun", "raviwaa?r", "itwaa?r", "रविवार", "इतवार", "ஞாயிறு?\\S*", "ஞாயிற்று\\S*")]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
FAR = rx("next week", "next month", "agle hafte", "agle mahine", "अगले हफ्ते", "अगले महीने", "அடுத்த வாரம்", "அடுத்த மாதம்", "(?:in |after )?(?:[4-9]|\\d\\d|four|five|six|seven|ten) (?:days|din)(?: \\w+)?", "a week", "ek hafte.*")
PAST = rx("yesterday", "was", "were", "wasn't", "wasnt", "came", "didn't", "missed", "tha", "thi", "the(?= nahi)", "aaya", "था", "थी", "थे", "आया", "நேற்று", "இருந்தேன்", "வரவில்லை", "எடுக்கவில்லை", "இல்லை")
SLOT_WORDS = [
    ("morning", rx("morning", "mrng", "morn", "forenoon", "before (?:noon|lunch)", "subah?", "subeh", "savere", "सुबह", "सवेरे", "காலை\\S*", "kaalai(?:la|yil)?", "first half")),
    ("afternoon", rx("afternoon", "aftrnoon", "noon", "lunch(?: ?time)?", "after lunch", "dopa?ha?r", "dopeher", "dupa?ha?r", "दोपहर", "மதிய\\S*", "பிற்பகல்", "madhiyam", "mathiyam", "second half")),
    ("evening", rx("evening", "evng", "eve", "night", "tonight", "shaa?m", "raat", "शाम", "रात", "மாலை\\S*", "இரவு", "சாயங்காலம்", "saayangaalam", "maalai(?:la|yil)?")),
]
NEGATED = re.compile(r"^\s*(?:ko |mein |me |को |में )?(?:nahi+n?|nhi|nai|not|mat|नहीं|नही|இல்லை|வேண்டாம்|illa|vendaam?)(?!\s*(?:tha|thi|था|थी))", re.I)
NEGATED_BEFORE = re.compile(r"(?:\bnot|\bno|\binstead of|\bexcept)\s+(?:in the |on |the )?$", re.I)
GREETING = rx("good (?:morning|afternoon|evening|night)", "shubh (?:prabhat|sandhya)", "सुप्रभात", "शुभ (?:प्रभात|संध्या)", "காலை வணக்கம்", "மாலை வணக்கம்")
CLOCK = re.compile(r"(?<!\d)(\d{1,2})(?:[:.]\d{2})?\s*(a\.?m\.?|p\.?m\.?|baje|bje|o'?clock|बजे|மணி\S*)", re.I)
AFTER_HOUR = re.compile(r"(?:after|around|about|by|before|at|till|post)\s+(\d{1,2})(?!\s*(?:days?|din|%|\d|st|nd|rd|th))", re.I)


def _last_kept(found: list[tuple[int, int, object]], text: str):
    """Of all mentions, drop negated ones ("kal nahi, parso") and return the last."""
    kept = [f for f in found if not NEGATED.match(text[f[1]:]) and not NEGATED_BEFORE.search(text[:f[0]])]
    return max(kept)[2] if kept else None


def read_day(text: str, today: date) -> date | None:
    clauses = [c for c in re.split(r"[.,;!?।\n]| but | lekin | par | और | लेकिन ", text) if c.strip()]
    present = [c for c in clauses if not PAST.search(c)]
    for scope in ([" , ".join(present)] if present else []) + [text]:
        found: list[tuple[int, int, object]] = []
        rest = scope
        for pattern, offset in DAYS:
            for m in list(pattern.finditer(rest)):
                found.append((m.start(), m.end(), today + timedelta(days=offset)))
                rest = rest[:m.start()] + "\0" * (m.end() - m.start()) + rest[m.end():]
        for weekday, pattern in enumerate(WEEKDAYS):
            for m in pattern.finditer(rest):
                found.append((m.start(), m.end(), today + timedelta(days=(weekday - today.weekday()) % 7)))
        found += _calendar_dates(rest, today)
        for m in FAR.finditer(rest):
            found.append((m.start(), m.end(), today + timedelta(days=7)))
        day = _last_kept(found, scope)
        if day:
            return day
    return None


def _calendar_dates(text: str, today: date) -> list[tuple[int, int, object]]:
    found = []
    month = "|".join(MONTHS)
    patterns = [rf"(?<!\d)(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:of )?({month})[a-z]*", rf"({month})[a-z]*\s*(\d{{1,2}})(?!\d)",
                r"(?<![\d/-])(\d{1,2})[/-](\d{1,2})(?![\d/-])", r"(?<!\d)(\d{1,2})(?:st|nd|rd|th| tareekh| tarikh| तारीख| தேதி)(?!\s*(?:cross|floor|main|street|lane|block|stage|phase|road|a\b))"]
    for i, pattern in enumerate(patterns):
        for m in re.finditer(pattern, text, re.I):
            if i == 0:
                d, mo = int(m[1]), MONTHS.index(m[2].lower()) + 1
            elif i == 1:
                d, mo = int(m[2]), MONTHS.index(m[1].lower()) + 1
            elif i == 2:
                d, mo = int(m[1]), int(m[2])
            else:
                d, mo = int(m[1]), today.month if int(m[1]) >= today.day else today.month % 12 + 1
            try:
                day = date(today.year, mo, d)
                if day < today - timedelta(days=60):
                    day = date(today.year + 1, mo, d)
                found.append((m.start(), m.end(), day))
            except ValueError:
                continue
    return found


def read_slot(text: str) -> str | None:
    text = GREETING.sub(lambda m: " " * len(m[0]), text)
    found: list[tuple[int, int, object]] = []
    rest = text
    for slot in ("afternoon", "morning", "evening"):   # "after noon" words first, they contain "noon"
        pattern = dict(SLOT_WORDS)[slot]
        for m in list(pattern.finditer(rest)):
            found.append((m.start(), m.end(), slot))
            rest = rest[:m.start()] + "\0" * (m.end() - m.start()) + rest[m.end():]
    if not found:
        for m in [*CLOCK.finditer(text), *AFTER_HOUR.finditer(text)]:
            hour = int(m[1])
            suffix = (m[2] if m.lastindex and m.lastindex > 1 else "").lower().replace(".", "")
            if hour > 23:
                continue
            if suffix == "pm" and hour < 12 or not suffix.startswith("a") and 1 <= hour <= 7:
                hour += 12
            found.append((m.start(), m.end(), "morning" if hour < 12 else "afternoon" if hour < 16 else "evening"))
    return _last_kept(found, text)


# --- address ------------------------------------------------------------------------------------------

PIN_LABEL = r"(?:pin\s?-?code|pin(?: ?no\.?)?|postal code|zip(?: ?code)?|पिन\s?कोड|पिन|பின்\s?கோடு|பின்|அஞ்சல் குறியீடு)"
PIN_GOOD = re.compile(rf"(?:{PIN_LABEL}\s*(?:is|hai|है|:|-|=|number)?\s*)?(?<!\d)([1-9]\d{{2}}\s?\d{{3}})(?!\d)(?:\s*(?:hai|है))?", re.I)
PIN_LABELLED = re.compile(rf"{PIN_LABEL}\s*(?:is|hai|है|:|-|=|number)?\s*(\d[\d ]{{1,8}}\d)(?!\d)(?:\s*(?:hai|है))?", re.I)
PIN_BARE = re.compile(r"(?:^|[,\s])(\d{4,5}|\d{7,8})\s*(?:hai|है)?[.।]?\s*$")
PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)")
LANDMARK_BEFORE = re.compile(r"(?:\bland ?mark\s*(?:is|hai|:|-)?|\bnear(?:by)?(?: to)?|\bopposite(?: to)?|\bopp\.?|\bbehind|\bnext to|\bbeside|\badjacent to|\bin front of|लैंडमार्क\s*(?:है|:)?|லேண்ட்மார்க்\s*:?|அடையாளம்\s*:?)\s+(.+)", re.I)
LANDMARK_AFTER = re.compile(r"(.+?)\s*(?:\bke (?:paas|pass|samne|saamne|peeche|piche|bagal(?: me\w*)?|nazdeek)\b|\bis the landmark\b|\blandmark hai\b|\barugil\b|के (?:पास|सामने|पीछे|बगल में|नजदीक|निकट)|அருகில்|அருகே|பக்கத்தில்|எதிரில்|எதிரே|பின்னால்)(?:\s*(?:hai|है))?", re.I)
CONTACT = re.compile(r"(?:my |mera |our )?(?:phone |mobile |contact |alternate )?(?:number|no\.?)\s*(?:is|hai|:)?\s*(?=\0)|(?:call|phone|contact)(?: me)? (?:on|at)\s*(?=\0)", re.I)
PROBLEM_WORDS = rx("wrong", "incorrect", "incomplete", "missing", "not (?:correct|right|complete)", "mistake", "changed?", "update", "correct", "galat", "adhoora", "adhura", "badal\\w*", "sahi nahi+n?", "missing tha",
                   "गलत", "अधूरा", "बदल\\S*", "सही नहीं", "நகல்", "தவறு", "தவறாக\\S*", "தப்பு", "மாற்ற\\S*", "முழுமையாக இல்லை", "thavaru", "thappu")
ADDRESS_WORDS = rx("address", "adress", "addres", "house (?:no\\.?|number)", "door (?:no\\.?|number)", "flat (?:no\\.?|number)", "pin ?code", "pin", "location", "landmark", "pata", "ghar ka number", "makaa?n number",
                   "पता", "पते", "मकान नंबर", "घर का नंबर", "पिनकोड", "पिन", "முகவரி\\S*", "வீட்டு எண்", "பின்கோடு", "mugavari")
LEAD_IN = re.compile(
    r"^\s*(?:(?:hi|hello|yes|haa?n|ok|sorry|please|actually|no|हाँ|हां|नहीं|माफ कीजिए|ஆம்|மன்னிக்கவும்)[\s,]+)*"
    r"(?:(?:the|my|our|mera|naya|sahi|मेरा|सही|नया|என்|என்னுடைய|சரியான|புதிய|correct|right|new|full|complete|updated|actual|delivery|poora|pura)\s+)*"
    r"(?:address|adress|pata|पता|முகவரி)\s*(?:is|should be|hai|ye hai|yeh hai|है|यह है|:|-)*\s*", re.I)
SMALL_LEAD = re.compile(r"^\s*(?:(?:it is|it's|its|it should be|this is|use|i live (?:at|in)|deliver (?:it )?to|send (?:it )?to|yeh? hai|ye|yeh|main|full address|correct one is|at|यह है|sorry|haa?n|yes|no|and|aur|और)[\s,:]+)+", re.I)
TRAIL = re.compile(r"[\s,.;:।-]*(?:\b(?:hai|please|pls|bhej do|par bhejo|pe bhejo|pe aana|and|aur)\b|है|और)?[\s,.;:।-]*$", re.I)
HOUSE = re.compile(r"\d")
STREET = rx("flat", "house", "plot", "door", "h\\.? ?no", "apartments?", "apt", "society", "nagar", "colony", "lane", "gali", "street", "road", "rd", "cross", "sector", "block", "floor", "tower", "villa", "layout", "phase", "enclave", "vihar", "marg", "makaa?n", "building", "residency", "heights", "park", "extension", "stage", "main road",
            "फ्लैट", "मकान", "नगर", "कॉलोनी", "गली", "रोड", "सेक्टर", "ब्लॉक", "प्लॉट", "பிளாட்", "தெரு", "நகர்", "சாலை", "வீடு", "பிளாக்", "எண்")


def _clean(part: str) -> str:
    return TRAIL.sub("", part.strip(" ,.;:।-")).strip(" ,.;:।-")


def read_address(text: str, expecting: str | None = None) -> tuple[dict, bool]:
    """Find house and street, landmark and pincode. `expecting` names the one part we just asked for.
    Returns (parts, says the address is wrong)."""
    parts: dict[str, str] = {}
    problem = bool(ADDRESS_WORDS.search(text) and PROBLEM_WORDS.search(text))
    rest = CONTACT.sub("", PHONE.sub("\0", text)).replace("\0", " ")

    labelled = PIN_LABELLED.search(rest)
    good = list(PIN_GOOD.finditer(rest))
    if good:                       # the last one wins: "not 560001, it is 560038"
        parts["pincode"] = good[-1][1].replace(" ", "")
        for m in reversed(good):
            rest = rest[:m.start()] + ", " + rest[m.end():]
    elif labelled:
        parts["bad_pincode"] = labelled[1].replace(" ", "")
        rest = rest[:labelled.start()] + ", " + rest[labelled.end():]
    else:
        bare = PIN_BARE.search(rest)
        if bare and (expecting == "pincode" or problem or STREET.search(rest)):
            parts["bad_pincode"] = bare[1]
            rest = rest[:bare.start()] + ", "

    # Sentences that only complain ("House no is missing.") carry no address. Drop them.
    sentences = [s for s in re.split(r"।\s*|(?<=[^\d\s]{3})[.!?:]\s+|\n", rest) if s.strip()]
    kept = [s for s in sentences if not (PROBLEM_WORDS.search(s) and ADDRESS_WORDS.search(s) and not re.search(r"\d", s))]
    line_parts: list[str] = []
    for segment in re.split(r"[,;\n।]|(?<=[^\d\s]{3})\.\s", " , ".join(kept)):
        segment = SMALL_LEAD.sub("", LEAD_IN.sub("", segment, count=1), count=1)
        after, before = LANDMARK_AFTER.search(segment), LANDMARK_BEFORE.search(segment)
        if before:
            head, mark = _clean(segment[:before.start()]), _clean(before[1])
            if head:
                line_parts.append(head)
            if mark:
                parts["landmark"] = mark
        elif after:
            parts["landmark"] = _clean(after[1])
        elif _clean(segment):
            line_parts.append(_clean(segment))

    line = ", ".join(line_parts)
    line = re.sub(rf"\b{PIN_LABEL}\b\s*(?:is|hai|है|number)?", "", line, flags=re.I).strip(" ,.-")
    if expecting == "landmark" and "landmark" not in parts and line and not HOUSE.search(line) \
            and not any(p.fullmatch(line) for p in (*YES, *NO, *THANKS)):
        parts["landmark"] = line
    elif expecting == "line1" and line:
        parts["line1"] = line
    elif HOUSE.search(line) and (STREET.search(line) or "pincode" in parts or "bad_pincode" in parts) and len(line) > 5:
        parts["line1"] = line
    return parts, problem


# --- everything together --------------------------------------------------------------------------------

def read(text: str, today: date, expecting: str | None = None) -> Reading:
    text = normalise(text)
    r = Reading(lang=language(text))
    r.stop = bool(STOP_ALONE.fullmatch(text)) or _any(STOP, text)
    r.abuse = _any(ABUSE, text)
    if r.stop:
        return r

    r.address, r.address_problem = read_address(text, expecting)
    if r.address.get("line1"):
        # Words inside an address ("Sunday Market Road", "Evening Lane 5") are not days or intents.
        words = text
        for value in (r.address["line1"], r.address.get("landmark", "")):
            for piece in value.split(", "):
                words = words.replace(piece, " ") if piece else words
    else:
        words = text
    r.day, r.slot = read_day(words, today), read_slot(words)
    r.bargain = _any(BARGAIN, words)
    r.not_ordered = _any(NOT_ORDERED, words)
    r.received = _any(RECEIVED, words)
    r.human = _any(HUMAN, words)
    r.prepaid = _any(PREPAID, words)
    r.question = next((k for k, p in QUESTIONS.items() if _any(p, words)), None)
    answer = NO_PROBLEM.sub(" ok ", words)
    r.no = _any(NO, answer)
    r.yes = (_any(YES, answer) or bool(THUMBS_UP.search(answer))) and not NOT_RIGHT.search(answer)
    r.wants = _any(WANTS, words)
    r.thanks = _any(THANKS, words)
    r.off_topic = _any(OFF_TOPIC, words)
    # A new day, slot or address means "not like that, like this", so "cancel" or "don't want" about the old
    # plan must not start a return. Plain refusals have none of these.
    r.refuse = _any(REFUSE, words) and not (r.day or r.slot or r.address or r.prepaid)
    if r.not_ordered and (r.day or r.slot):
        r.not_ordered = False
    return r
