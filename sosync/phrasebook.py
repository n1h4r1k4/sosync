"""How people really write during a flood: the held-out message set.

The first version of SOSync wrote every message from a few templates in English, Hinglish and Tanglish, and the
no-AI keyword reader was written against those templates. This module writes the same floods (same families,
same places, same times) in the way messages actually arrive in an Indian city:

- eight languages and scripts: English, Hindi in Devanagari, Hinglish, Tamil in Tamil script, Tanglish, and
  Telugu, Malayalam and Bengali typed in Roman letters, with place names sometimes in the local script;
- new phrasings for every kind of message, none of them copied from the original templates;
- head counts as words or as family lists ("me, my wife and our 3 kids"), SMS shorthand, typos,
  and voice notes run through speech-to-text ("number eleven second cross kamala nagar").

Neither reader was tuned on these: the keyword rules were written for the original templates, and the AI reader's
prompt names no phrase from here. Select with SOSYNC_MESSAGES=realistic (the default) or =templates.
"""
import random
import re

from . import city

LANGS = {"english": 0.18, "hinglish": 0.12, "hindi": 0.12, "tanglish": 0.12, "tamil": 0.16, "tenglish": 0.1,
         "manglish": 0.1, "banglish": 0.1}
NATIVE = {"hindi", "tamil"}  # written in their own script

# --- places in the local script -------------------------------------------------------------------------------
WARD_NATIVE = {
    "hindi": {"Gandhi Puram": "गांधी पुरम", "Periyar Nagar": "पेरियार नगर", "Hill Top": "हिल टॉप", "Rail Nagar": "रेल नगर",
              "Old Town": "ओल्ड टाउन", "Market Area": "मार्केट एरिया", "Meenavar Kuppam": "मीनवर कुप्पम",
              "Lake View": "लेक व्यू", "Kamala Nagar": "कमला नगर", "Anna Colony": "अन्ना कॉलोनी"},
    "tamil": {"Gandhi Puram": "காந்தி புரம்", "Periyar Nagar": "பெரியார் நகர்", "Hill Top": "ஹில் டாப்",
              "Rail Nagar": "ரயில் நகர்", "Old Town": "பழைய ஊர்", "Market Area": "மார்க்கெட் ஏரியா",
              "Meenavar Kuppam": "மீனவர் குப்பம்", "Lake View": "லேக் வியூ", "Kamala Nagar": "கமலா நகர்",
              "Anna Colony": "அண்ணா காலனி"},
}
LANDMARK_NATIVE = {  # id: (Hindi, Tamil)
    "L01": ("सरकारी हायर सेकेंडरी स्कूल", "அரசு மேல்நிலைப் பள்ளி"), "L02": ("नीरपुर सरकारी अस्पताल", "நீர்பூர் அரசு மருத்துவமனை"),
    "L03": ("फायर स्टेशन", "தீயணைப்பு நிலையம்"), "L04": ("गांधी पुरम कम्युनिटी हॉल", "காந்தி புரம் சமுதாயக் கூடம்"),
    "L05": ("श्री लक्ष्मी कल्याण मंडपम", "ஸ்ரீ லட்சுமி கல்யாண மண்டபம்"), "L06": ("श्री लक्ष्मी स्कूल", "ஸ்ரீ லட்சுமி பள்ளி"),
    "L07": ("मुरुगन मंदिर", "முருகன் கோவில்"), "L08": ("मुरुगन मंदिर", "முருகன் கோவில்"),
    "L09": ("नीली पानी की टंकी", "நீல தண்ணீர் தொட்டி"), "L10": ("ओवरहेड पानी की टंकी", "மேல்நிலை நீர்த் தொட்டி"),
    "L11": ("पुराना बस स्टैंड", "பழைய பஸ் ஸ்டாண்ட்"), "L12": ("नया बस स्टैंड", "புது பஸ் ஸ்டாண்ட்"),
    "L13": ("जामा मस्जिद", "ஜாமியா பள்ளிவாசல்"), "L14": ("सेंट मैरी चर्च", "புனித மரியன்னை ஆலயம்"),
    "L15": ("मछली बाज़ार", "மீன் மார்க்கெட்"), "L16": ("लेक व्यू पार्क", "லேக் வியூ பார்க்"),
    "L17": ("पेरिया एरी बांध", "பெரிய ஏரிக் கரை"), "L18": ("राशन दुकान नंबर 4", "ரேஷன் கடை எண் 4"),
    "L19": ("राशन दुकान नंबर 9", "ரேஷன் கடை எண் 9"), "L20": ("रेलवे स्टेशन", "ரயில் நிலையம்"),
    "L21": ("संगम थिएटर", "சங்கம் தியேட்டர்"), "L22": ("गणेश मंदिर", "பிள்ளையார் கோவில்"),
    "L23": ("हनुमान मंदिर", "ஆஞ்சநேயர் கோவில்"), "L24": ("बिग बाज़ार चौराहा", "பிக் பஜார் சந்திப்பு"),
    "L25": ("कमला नगर बस स्टॉप", "கமலா நகர் பஸ் ஸ்டாப்"), "L26": ("अन्ना कॉलोनी डाकघर", "அண்ணா காலனி தபால் நிலையம்"),
    "L27": ("पेट्रोल पंप", "பெட்ரோல் பங்க்"), "L28": ("पेट्रोल पंप", "பெட்ரோல் பங்க்"),
    "L29": ("प्राथमिक स्वास्थ्य केंद्र", "ஆரம்ப சுகாதார நிலையம்"), "L30": ("मछुआरा सामुदायिक भवन", "மீனவர் சமுதாயக் கூடம்"),
    "L31": ("ओल्ड टाउन सब्ज़ी मंडी", "பழைய ஊர் சந்தை"), "L32": ("नीरू नदी का पुल", "நீரு ஆற்றுப் பாலம்"),
    "L33": ("अन्ना की मूर्ति", "அண்ணா சிலை"), "L34": ("कमला नगर पार्क", "கமலா நகர் பூங்கா"),
    "L35": ("रेलवे क्वार्टर्स", "ரயில்வே குவார்ட்டர்ஸ்"),
}
REL = {  # behind / near / opposite / next to, as each language puts it after (or before) the landmark
    "english": {"behind": ["behind", "right behind"], "near": ["near", "close to"], "opposite": ["opposite", "across from"],
                "next to": ["next to", "beside"]},
    "hinglish": {"behind": ["ke peeche"], "near": ["ke paas", "ke nazdeek"], "opposite": ["ke saamne"], "next to": ["ke bagal mein"]},
    "hindi": {"behind": ["के पीछे"], "near": ["के पास"], "opposite": ["के सामने"], "next to": ["के बगल में"]},
    "tanglish": {"behind": ["pinnadi", "pinnaadi"], "near": ["pakkathula", "kitta"], "opposite": ["ethirla", "opposite la"],
                 "next to": ["pakkathula"]},
    "tamil": {"behind": ["பின்னாடி"], "near": ["பக்கத்துல"], "opposite": ["எதிர்ல"], "next to": ["பக்கத்துல"]},
    "tenglish": {"behind": ["venaka"], "near": ["daggara"], "opposite": ["edurugaa"], "next to": ["pakkana"]},
    "manglish": {"behind": ["purakil"], "near": ["aduthu"], "opposite": ["ethirvasham"], "next to": ["thottaduthu"]},
    "banglish": {"behind": ["er pechone"], "near": ["er kache"], "opposite": ["er ulto dike"], "next to": ["er pashe"]},
}
IN_WARD = {"english": "in {}", "hinglish": "{} mein", "hindi": "{} में", "tanglish": "{} la", "tamil": "{}ல",
           "tenglish": "{} lo", "manglish": "{} il", "banglish": "{} e"}

# --- people, water, vulnerability, shelter -------------------------------------------------------------------------
WORDS = {
    "english": ["", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"],
    "hinglish": ["", "ek", "do", "teen", "char", "paanch", "chhe", "saat", "aath", "nau", "das"],
    "hindi": ["", "एक", "दो", "तीन", "चार", "पाँच", "छह", "सात", "आठ", "नौ", "दस"],
    "tanglish": ["", "oruthar", "rendu", "moonu", "naalu", "anju", "aaru", "ezhu", "ettu", "onbadhu", "pathu"],
    "tamil": ["", "ஒருவர்", "இரண்டு", "மூன்று", "நான்கு", "ஐந்து", "ஆறு", "ஏழு", "எட்டு", "ஒன்பது", "பத்து"],
    "tenglish": ["", "okaru", "iddaru", "mugguru", "naluguru", "aiduguru", "aaruguru", "eduguru", "enimidi mandi",
                 "tommidi mandi", "padi mandi"],
    "manglish": ["", "oral", "randu", "moonnu", "naalu", "anju", "aaru", "ezhu", "ettu", "onpathu", "pathu"],
    "banglish": ["", "ek", "dui", "tin", "char", "panch", "chhoy", "saat", "aat", "noy", "dosh"],
}
UNIT = {"hinglish": " log", "hindi": " लोग", "tanglish": " per", "tamil": " பேர்", "tenglish": " mandi", "manglish": " per",
        "banglish": " jon"}

WATER = {  # ankle, knee, waist, chest, neck
    "english": ["ankle deep", "up to our knees", "waist deep", "chest high", "up to our necks"],
    "hinglish": ["takhno", "ghutno", "kamar", "seene", "gardan"],
    "hindi": ["टखनों", "घुटनों", "कमर", "छाती", "गले"],
    "tanglish": ["kanukkal", "muttu", "idupu", "nenju", "kazhuthu"],
    "tamil": ["கணுக்கால்", "முட்டி", "இடுப்பு", "நெஞ்சு", "கழுத்து"],
    "tenglish": ["cheelamanda", "mokalla", "nadumu", "chaati", "meda"],
    "manglish": ["kanankaal", "muttu", "ara", "nenju", "kazhuthu"],
    "banglish": ["gorali", "hantu", "komor", "buk", "gola"],
}
WATER_CLAUSE = {"english": "water {}", "hinglish": "paani {} tak", "hindi": "पानी {} तक", "tanglish": "thanni {} varaikum",
                "tamil": "தண்ணி {} வரைக்கும்", "tenglish": "neellu {} varaku", "manglish": "vellam {} vare",
                "banglish": "jol {} obdhi"}

VULN = {
    "english": {
        "elderly": ["My nani is 85, she can barely walk.", "Grandpa (78) is with us, can't manage the stairs."],
        "elderly2": ["Both my parents are above 75, dad has a heart condition."],
        "infant": ["We have a newborn, just 3 weeks.", "my 4 month old daughter is with us"],
        "pregnant": ["My wife is expecting, due any day now.", "my sister is 9 months pregnant"],
        "bedridden": ["Dad is paralysed on one side, we cannot lift him.", "my mother is bed ridden"],
        "insulin": ["Mom is a sugar patient and her insulin is over.", "amma diabetic, no insulin left since yesterday"],
        "dialysis": ["My uncle missed his dialysis today.", "dad is a kidney patient, his dialysis was due today"],
        "disabled": ["My brother is in a wheelchair.", "my son is differently abled, he can't walk"],
        "injured": ["My son has a deep cut on his leg, bleeding a lot.", "husband fell and hit his head, blood is not stopping"],
    },
    "hinglish": {
        "elderly": ["Nani 85 ki hain, chal nahi sakti."], "elderly2": ["Mummy papa dono 75+ hain, papa heart patient hain."],
        "infant": ["Ek chhota baby hai, 2 mahine ka."], "pregnant": ["Wife ko 9 mahina chal raha hai, delivery kabhi bhi ho sakti hai."],
        "bedridden": ["Papa ko lakwa hai, bistar se uth nahi sakte."], "insulin": ["Mummy sugar ki patient hain, insulin khatam."],
        "dialysis": ["Chachaji ka dialysis aaj hona tha."], "disabled": ["Bhaiya wheelchair use karte hain."],
        "injured": ["Bete ka pair kat gaya, bahut khoon nikal raha hai."],
    },
    "hindi": {
        "elderly": ["दादी 82 साल की हैं, चल नहीं पातीं।"], "elderly2": ["घर में दो बुज़ुर्ग हैं, पापा को दिल की बीमारी है।"],
        "infant": ["साथ में 3 महीने का बच्चा है।"], "pregnant": ["पत्नी 8 महीने की गर्भवती है।"],
        "bedridden": ["पापा लकवे की वजह से बिस्तर पर हैं, उठा नहीं सकते।"], "insulin": ["माँ को शुगर है, इंसुलिन खत्म हो गई है।"],
        "dialysis": ["चाचा का आज डायलिसिस है, बहुत कमज़ोर हैं।"], "disabled": ["भाई व्हीलचेयर पर है।"],
        "injured": ["बेटे के पैर में गहरी चोट है, खून बह रहा है।"],
    },
    "tanglish": {
        "elderly": ["Thatha ku 80 vayasu aachu, nadakka mudiyaadhu."], "elderly2": ["Amma appa rendu perum vayasaanavanga, appa heart patient."],
        "infant": ["2 maasa paapa irukku."], "pregnant": ["En manaivi 9 maasam, eppo venaalum delivery aagalaam."],
        "bedridden": ["Appa paralysis la padukkaila irukkaru."], "insulin": ["Amma sugar patient, insulin mudinjiduchu."],
        "dialysis": ["Mama ku dialysis panna vendiya naal inniku."], "disabled": ["Thambi wheelchair la dhaan."],
        "injured": ["Paiyan kaal la aazhamana vettu, ratham nikkala."],
    },
    "tamil": {
        "elderly": ["பாட்டிக்கு 82 வயசு, நடக்க முடியாது."], "elderly2": ["வீட்டுல ரெண்டு வயசானவங்க இருக்காங்க, அப்பாவுக்கு இதய நோய்."],
        "infant": ["3 மாச குழந்தை இருக்கு."], "pregnant": ["என் மனைவி 8 மாசம் கர்ப்பமா இருக்காங்க."],
        "bedridden": ["அப்பா பக்கவாதத்தால படுக்கையில இருக்காரு, தூக்க முடியல."], "insulin": ["அம்மாவுக்கு சுகர், இன்சுலின் தீர்ந்துடுச்சு."],
        "dialysis": ["மாமாவுக்கு இன்னைக்கு டயாலிசிஸ், ரொம்ப பலவீனமா இருக்காரு."], "disabled": ["தம்பி வீல்சேர்ல இருக்கான்."],
        "injured": ["பையன் கால்ல பெரிய காயம், ரத்தம் நிக்கல."],
    },
    "tenglish": {
        "elderly": ["Ammamma ki 82 years, nadavaleru."], "elderly2": ["Intlo iddaru peddavallu unnaru, nanna ki heart problem."],
        "infant": ["3 nelala pasipapa undi."], "pregnant": ["Naa bharya 8 nelala garbhavati."],
        "bedridden": ["Nanna stroke tarvata manchamlone unnaru, ettalem."], "insulin": ["Amma ki sugar, insulin aipoyindi."],
        "dialysis": ["Babai ki eeroju dialysis, chala weak ga unnaru."], "disabled": ["Tammudu wheelchair lo untadu."],
        "injured": ["Abbayi kaaluki pedda gaayam, raktham aagatledu."],
    },
    "manglish": {
        "elderly": ["Ammachikku 82 vayassu, nadakkan pattilla."], "elderly2": ["Veettil randu prayamaya aalukal undu, achanu heart problem undu."],
        "infant": ["3 maasam aaya kunju undu."], "pregnant": ["Ente bharya 8 maasam garbhini aanu."],
        "bedridden": ["Achan stroke vannu kidappilaanu, eduthu kondupokan pattilla."], "insulin": ["Ammakku sugar undu, insulin theernnu."],
        "dialysis": ["Ammavanu innu dialysis undu, valare ksheenam aanu."], "disabled": ["Aniyan wheelchair il aanu."],
        "injured": ["Monte kaalil valiya murivu, raktham nilkkunnilla."],
    },
    "banglish": {
        "elderly": ["Thakuma 82 bochor, hantte parena."], "elderly2": ["Barite duijon boyosko manush, babar heart er problem."],
        "infant": ["3 maser baccha ache sathe."], "pregnant": ["Amar bou 8 maser pregnant."],
        "bedridden": ["Baba stroke er por bichanay, tulte parchi na."], "insulin": ["Mayer sugar, insulin shesh hoye geche."],
        "dialysis": ["Kakur aaj dialysis, khub durbol."], "disabled": ["Bhai wheelchair e."],
        "injured": ["Cheler paye gobhir kata, rokto porche."],
    },
}
VULN_RELATIVE = {  # what a relative far away knows
    "english": {"elderly": "There are old people at home, they can't walk much.", "insulin": "Mom needs her insulin.",
                "bedridden": "Dad can't get out of bed.", "infant": "There's a newborn too.",
                "pregnant": "My sister is due any day.", "dialysis": "Uncle needs dialysis today."},
    "hinglish": {"elderly": "Ghar mein bade-buzurg hain.", "insulin": "Mummy ki insulin khatam hai.",
                 "bedridden": "Papa bistar se uth nahi sakte.", "infant": "Chhota baby bhi hai.", "pregnant": "Didi pregnant hai.",
                 "dialysis": "Mamaji ka dialysis hai aaj."},
    "hindi": {"elderly": "घर में बुज़ुर्ग हैं।", "insulin": "माँ को इंसुलिन चाहिए।", "bedridden": "पापा बिस्तर पर हैं।",
              "infant": "छोटा बच्चा भी है।", "pregnant": "बहन गर्भवती है।", "dialysis": "चाचा को डायलिसिस चाहिए।"},
    "tanglish": {"elderly": "Veetla periyavanga irukkanga.", "insulin": "Amma ku insulin theevai.", "bedridden": "Appa padukkaila dhaan.",
                 "infant": "Kutti paapa irukku.", "pregnant": "Akka pregnant ah irukka.", "dialysis": "Mama ku dialysis pannanum."},
    "tamil": {"elderly": "வீட்டுல வயசானவங்க இருக்காங்க.", "insulin": "அம்மாவுக்கு இன்சுலின் வேணும்.", "bedridden": "அப்பா படுக்கையில இருக்காரு.",
              "infant": "சின்ன குழந்தையும் இருக்கு.", "pregnant": "என் தங்கச்சி கர்ப்பமா இருக்கா.", "dialysis": "மாமாவுக்கு டயாலிசிஸ் வேணும்."},
    "tenglish": {"elderly": "Intlo peddavallu unnaru.", "insulin": "Amma ki insulin kavali.", "bedridden": "Nanna manchamlo unnaru.",
                 "infant": "Chinna papa kuda undi.", "pregnant": "Maa chelli garbhavati.", "dialysis": "Babai ki dialysis kavali."},
    "manglish": {"elderly": "Veettil prayamaya aalukal undu.", "insulin": "Ammakku insulin venam.", "bedridden": "Achan kidappilaanu.",
                 "infant": "Cheriya kunjum undu.", "pregnant": "Ente aniyathi garbhini aanu.", "dialysis": "Ammavanu dialysis venam."},
    "banglish": {"elderly": "Barite boyosko manush ache.", "insulin": "Maa er insulin lagbe.", "bedridden": "Baba bichanay.",
                 "infant": "Chhoto baccha o ache.", "pregnant": "Amar bon pregnant.", "dialysis": "Kakur dialysis lagbe."},
}
REFUGE = {  # terrace, two-storey (upper floor), single-storey
    "english": {"terrace": ["We all climbed onto the roof.", "we r on the terrace now"],
                "two-storey": ["Moved everyone to the first floor.", "we are upstairs for now"],
                "single-storey": ["It's a one floor house, nowhere higher to go.", "ground floor house, can't go up"]},
    "hinglish": {"terrace": ["Sab chhat pe aa gaye hain."], "two-storey": ["Pehli manzil pe shift ho gaye."],
                 "single-storey": ["Ghar ek hi floor ka hai, upar jaane ki jagah nahi."]},
    "hindi": {"terrace": ["हम सब छत पर चढ़ गए हैं।"], "two-storey": ["ऊपर वाले कमरे में आ गए हैं।"],
              "single-storey": ["एक मंज़िला घर है, ऊपर जाने की जगह नहीं।"]},
    "tanglish": {"terrace": ["Ellarum mottai maadi la irukom."], "two-storey": ["First floor ku poyitom."],
                 "single-storey": ["Ground floor veedu dhaan, maadi illa."]},
    "tamil": {"terrace": ["எல்லாரும் மொட்டை மாடியில இருக்கோம்."], "two-storey": ["முதல் மாடிக்கு போயிட்டோம்."],
              "single-storey": ["தரை வீடு தான், மேல போக இடமில்ல."]},
    "tenglish": {"terrace": ["Andaram terrace meedaki ekkam."], "two-storey": ["Pai floor ki vellipoyam."],
                 "single-storey": ["Okate floor illu, paiki vellalem."]},
    "manglish": {"terrace": ["Ellarum terrace il kayari."], "two-storey": ["Mukalile nilayil aanu."],
                 "single-storey": ["Oru nila veedu aanu, mukalil pokan sthalam illa."]},
    "banglish": {"terrace": ["Amra sobai chhade uthe gechi."], "two-storey": ["Dotolay uthe gechi."],
                 "single-storey": ["Ektola bari, upore jawar jayga nei."]},
}
KIN = {
    "english": {"parents": "parents", "grandparents": "grandparents", "sister's family": "sister's family", "uncle's family": "uncle's family"},
    "hinglish": {"parents": "mummy papa", "grandparents": "dada dadi", "sister's family": "didi ki family", "uncle's family": "mama ki family"},
    "hindi": {"parents": "माता-पिता", "grandparents": "दादा-दादी", "sister's family": "बहन का परिवार", "uncle's family": "चाचा का परिवार"},
    "tanglish": {"parents": "amma appa", "grandparents": "thatha paati", "sister's family": "akka family", "uncle's family": "chithappa family"},
    "tamil": {"parents": "அம்மா அப்பா", "grandparents": "தாத்தா பாட்டி", "sister's family": "அக்கா குடும்பம்", "uncle's family": "மாமா குடும்பம்"},
    "tenglish": {"parents": "amma nanna", "grandparents": "tatayya ammamma", "sister's family": "akka family", "uncle's family": "babai family"},
    "manglish": {"parents": "achanum ammayum", "grandparents": "appooppanum ammoommayum", "sister's family": "chechiyude family",
                 "uncle's family": "ammavante family"},
    "banglish": {"parents": "baba ma", "grandparents": "dadu dida", "sister's family": "didir poribar", "uncle's family": "kakur poribar"},
}


# --- small helpers ---------------------------------------------------------------------------------------------
def _tidy(text: str) -> str:
    return re.sub(r"\s+([.,।])", r"\1", re.sub(r"\s{2,}", " ", text)).strip()


def _typos(text: str, rng: random.Random, p: float = 0.3) -> str:
    """Thumb typos: swap two letters inside a word or two. Never touches digits."""
    if rng.random() > p:
        return text
    words = text.split(" ")
    for _ in range(rng.choice([1, 2])):
        i = rng.randrange(len(words))
        w = words[i]
        if len(w) >= 5 and w.isalpha() and w.isascii():
            j = rng.randrange(1, len(w) - 2)
            words[i] = w[:j] + w[j + 1] + w[j] + w[j + 2:]
    return " ".join(words)


def _spoken(n: int) -> str:
    ones = WORDS["english"] + ["eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
                               "eighteen", "nineteen"]
    tens = {2: "twenty", 3: "thirty", 4: "forty", 5: "fifty", 6: "sixty", 7: "seventy", 8: "eighty", 9: "ninety"}
    if n < 20:
        return ones[n] if n else "zero"
    return tens[n // 10] + ("" if n % 10 == 0 else " " + ones[n % 10])


ORDINAL_SPOKEN = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth", 7: "seventh", 8: "eighth", 9: "ninth"}


def _ward(name: str, lang: str, rng: random.Random) -> str:
    if lang in NATIVE and rng.random() < 0.6:
        return WARD_NATIVE[lang][name]
    return name


def _landmark(lm: city.Landmark, lang: str, rng: random.Random) -> str:
    if lang in NATIVE and lm.id in LANDMARK_NATIVE and rng.random() < 0.6:
        return LANDMARK_NATIVE[lm.id][0 if lang == "hindi" else 1]
    if lang in ("english", "hinglish", "tanglish") and lm.aliases and rng.random() < 0.3:
        return lm.aliases[0]
    return lm.name


def _address(h, lang: str, rng: random.Random, spoken: bool = False) -> str:
    house, cross, w = city.address_of(h.x, h.y, odd=rng.random() < 0.5)
    if spoken:
        return f"number {_spoken(house)} {ORDINAL_SPOKEN.get(cross, str(cross))} cross {w.name.lower()}"
    form = rng.choice(["No. {h}, {c} Cross, {w}", "#{h}, {c} cross, {w}", "H.No {h} {c} cross {w}", "door no {h}, {c} cross, {w}"]
                      if lang == "english" else ["No. {h}, {c} Cross, {w}", "{h}, {c} cross, {w}"])
    return form.format(h=house, c=city.ordinal(cross), w=_ward(w.name, lang, rng))


def location(h, style: str, lang: str, rng: random.Random, spoken: bool = False) -> str:
    lm = city.LANDMARK_BY_ID.get(h.landmark or "")
    if style == "address" or lm is None and style in ("landmark", "ambiguous"):
        return _address(h, lang, rng, spoken)
    ward = _ward(h.ward, lang, rng)
    if style in ("landmark", "ambiguous"):
        rel = rng.choice(REL[lang][h.relation])
        name = _landmark(lm, lang, rng)
        where = "" if style == "ambiguous" else ", " + ward
        if spoken:
            return f"{rel} {name.lower()}" + ("" if style == "ambiguous" else f" {h.ward.lower()}")
        if lang == "english":
            return f"{rel} {name}{where}"
        return f"{name} {rel}{where}"
    return IN_WARD[lang].format(ward)


def count(n: int, lang: str, rng: random.Random, h_vuln: list | None = None) -> str:
    """A head count the way people write it: digits, words, or (in English) a list of who is there."""
    if lang == "english":
        forms = [f"{n} people", f"we r {n}", f"{WORDS['english'][n]} of us", f"{n} members"]
        if n >= 3 and not h_vuln:
            forms.append(f"me, my wife and our {n - 2} kids" if n - 2 > 1 else "me, my wife and our son")
        return rng.choice(forms)
    word = WORDS[lang][n] if n < len(WORDS[lang]) else str(n)
    if lang in ("tenglish",):
        return rng.choice([f"{n} mandi", word])
    if lang == "tamil" and n == 1:
        return rng.choice(["1 பேர்", word])
    return rng.choice([f"{n}{UNIT[lang]}", f"{word}{UNIT[lang]}"])


def _water(h, t: int, peak: float, lang: str) -> str:
    from .scenario import water_bucket, water_level
    return WATER[lang][water_bucket(city.depth(h.x, h.y, water_level(t, peak)))]


def _vuln(h, lang: str, rng: random.Random) -> str:
    keys = ["elderly2" if v == "elderly" and h.people >= 4 else v for v in h.vulnerable[:2]]
    return " ".join(_typos(rng.choice(VULN[lang][k]), rng, 0.2) for k in keys)


# --- the writers (same signatures as the template writers in scenario.py) -------------------------------------------
def write_sos(h, style: str, t: int, peak: float, rng: random.Random) -> str:
    lang = h.lang
    voice = lang == "english" and rng.random() < 0.3
    loc = location(h, style, lang, rng, spoken=voice)
    n = count(h.people, lang, rng, h.vulnerable)
    w = _water(h, t, peak, lang)
    vuln = _vuln(h, lang, rng)
    refuge = _typos(rng.choice(REFUGE[lang][h.refuge]), rng, 0.2)
    water = WATER_CLAUSE[lang].format(w)
    if voice:
        n = "just me" if h.people == 1 else f"{WORDS['english'][h.people]} people"
        body = (f"hello hello can you hear me {'it is' if h.people == 1 else 'we are'} {n} in the house {loc} {vuln} {refuge} {water} now "
                f"please send somebody fast")
        body = re.sub(r"[^\w\s']", "", body.lower()).replace("boat", "bought").replace("stuck", "stock")
        return "[Voice note, auto-transcribed] " + _tidy(body)
    templates = {
        "english": [f"pls hlp!! {loc}, {n} stuck. {vuln} {water}. send boat asap 🙏",
                    f"Is anyone there? {n} trapped in our house {loc}. {vuln} {refuge} The {water} now. Please come fast.",
                    f"Stranded since morning {loc}. {n}. {vuln} {refuge} {water.capitalize()}. Need a boat urgently!!"],
        "hinglish": [f"Koi hai?? {loc} hum {n} fase hain. {vuln} {water.capitalize()} pahunch gaya. Nav bhejo jaldi 🙏",
                     f"Plz help, {loc} ghar mein {n} hain. {vuln} {refuge} Jaldi aao",
                     f"Emergency!! {loc}, {n} phase hue. {vuln} {water}, {refuge.lower()}"],
        "hindi": [f"कृपया मदद करो!! {loc} हम {n} फंसे हुए हैं। {vuln} {water} आ गया है। जल्दी नाव भेजो 🙏",
                  f"SOS {loc} - {n} घर में फंसे हैं। {vuln} {refuge} जल्दी बचाओ",
                  f"भैया कोई तो मदद करो, {loc} हम {n} हैं। {vuln} {refuge} {water} है"],
        "tanglish": [f"Yaaravadhu kaapathunga!! {loc} {n} maatikittu irukom. {vuln} {water.capitalize()} vandhuduchu. Boat anuppunga 🙏",
                     f"Plz help, {loc} veetla {n} irukom. {vuln} {refuge} Seekiram vaanga",
                     f"Emergency {loc}, {n}. {vuln} {water}, {refuge.lower()}"],
        "tamil": [f"உதவி பண்ணுங்க!! {loc} {n} மாட்டிக்கிட்டோம். {vuln} {water} வந்துடுச்சு. போட் அனுப்புங்க 🙏",
                  f"SOS {loc}, {n} உள்ள இருக்கோம். {vuln} {refuge} சீக்கிரம் வாங்க",
                  f"அண்ணா ப்ளீஸ், {loc} வீட்டுல {n} இருக்கோம். {vuln} {refuge} {water}"],
        "tenglish": [f"Please help cheyyandi!! {loc} {n} chikkukunnam. {vuln} {water.capitalize()} vachayi. Boat pampandi 🙏",
                     f"SOS {loc}, intlo {n} unnam. {vuln} {refuge} Tondaraga randi",
                     f"Anna evaraina kaapadandi, {loc} {n} unnam. {vuln} {refuge}"],
        "manglish": [f"Aarenkilum sahayikkane!! {loc} {n} kudungi kidakkunnu. {vuln} {water.capitalize()} aayi. Boat ayakkane 🙏",
                     f"SOS {loc}, veettil {n} undu. {vuln} {refuge} Vegam varane",
                     f"Chetta aarenkilum rakshikkane, {loc} njangal {n} undu. {vuln} {refuge}"],
        "banglish": [f"Please bachan!! {loc} amra {n} atke achi. {vuln} {water.capitalize()} uthe geche. Nouka pathan 🙏",
                     f"SOS {loc}, barite {n} achi. {vuln} {refuge} Taratari ashun",
                     f"Dada keu sahajjo korun, {loc} amra {n}. {vuln} {refuge}"],
    }
    return _tidy(rng.choice(templates[lang]))


def write_relative(h, rng: random.Random) -> str:
    lang = h.lang if rng.random() < 0.7 else "english"
    lm = city.LANDMARK_BY_ID.get(h.landmark or "")
    near = ""
    if lm and rng.random() < 0.6:
        name = _landmark(lm, lang, rng)
        near = {"english": f" near {name}", "hinglish": f", {name} ke paas", "hindi": f", {name} के पास",
                "tanglish": f", {name} pakkathula", "tamil": f", {name} பக்கத்துல", "tenglish": f", {name} daggara",
                "manglish": f", {name} aduthu", "banglish": f", {name} er kache"}[lang]
    known = [v for v in h.vulnerable if v in VULN_RELATIVE[lang]][:1]
    vuln = " ".join(VULN_RELATIVE[lang][v] for v in known)
    kin = KIN[lang][h.kin]
    ward = _ward(h.ward, lang, rng)
    cnt = ""
    if rng.random() < 0.5:
        n = max(1, h.people - rng.choice([0, 0, 1, 2]))
        cnt = {"english": f" There are {n} of them.", "hinglish": f" {n} log hain.", "hindi": f" {n} लोग हैं।",
               "tanglish": f" {n} per irukkanga.", "tamil": f" {n} பேர் இருக்காங்க.", "tenglish": f" {n} mandi unnaru.",
               "manglish": f" {n} per undu.", "banglish": f" {n} jon ache."}[lang]
    city_ = h.relative_city
    text = rng.choice({
        "english": [f"Can someone check on my {kin} in {ward}{near}?{cnt} Phone switched off since morning. {vuln} "
                    f"I'm in {city_}, can't reach them. Pls 🙏",
                    f"My {kin} are trapped at home in {ward}{near}.{cnt} {vuln} Please send someone, I'm in {city_}."],
        "hinglish": [f"Mere {kin} {ward} mein phase hue hain{near}.{cnt} Phone off aa raha hai subah se. {vuln} "
                     f"Plz koi check karo, main {city_} mein hoon."],
        "hindi": [f"मेरे {kin} {ward} में फंसे हैं{near}।{cnt} सुबह से फोन नहीं लग रहा। {vuln} कोई देख लो प्लीज़, मैं {city_} में हूँ।"],
        "tanglish": [f"En {kin} {ward} la maatikittu irukkanga{near}.{cnt} Phone switch off nu varudhu. {vuln} "
                     f"Yaaravadhu paarunga plz, naan {city_} la irukken."],
        "tamil": [f"என் {kin} {ward}ல மாட்டிக்கிட்டாங்க{near}.{cnt} காலையில இருந்து போன் போகல. {vuln} "
                  f"யாராவது பாருங்க, நான் {city_}ல இருக்கேன்."],
        "tenglish": [f"Maa {kin} {ward} lo chikkukunnaru{near}.{cnt} Podduna nunchi phone kalavatledu. {vuln} "
                     f"Evaraina chudandi please, nenu {city_} lo unna."],
        "manglish": [f"Ente {kin} {ward} il kudungi{near}.{cnt} Raavile muthal phone kittunnilla. {vuln} "
                     f"Aarenkilum onnu nokkane, njan {city_} il aanu."],
        "banglish": [f"Amar {kin} {ward} e atke ache{near}.{cnt} Sokal theke phone lagche na. {vuln} "
                     f"Keu ektu dekhun please, ami {city_} te achi."],
    }[lang])
    return _tidy(text)


def write_update(h, t: int, peak: float, rng: random.Random) -> str:
    lang = h.lang
    w = _water(h, t, peak, lang)
    b = rng.choice([5, 8, 12, 15])
    roof = h.refuge == "terrace"
    extra = rng.choice({
        "english": [f"battery at {b}%", "kids are crying"] + (["we all moved to the roof"] if roof else []),
        "hinglish": [f"battery {b}% bachi hai", "bacche ro rahe hain"] + (["sab chhat pe chale gaye"] if roof else []),
        "hindi": [f"फोन की बैटरी {b}% है", "बच्चे डर रहे हैं"] + (["सब छत पर आ गए"] if roof else []),
        "tanglish": [f"charge {b}% dhaan irukku", "kozhandhainga azhudhuttu irukkanga"] + (["ellarum mottai maadi la irukom"] if roof else []),
        "tamil": [f"போன் சார்ஜ் {b}% தான்", "பசங்க பயப்படுறாங்க"] + (["எல்லாரும் மாடிக்கு வந்துட்டோம்"] if roof else []),
        "tenglish": [f"phone charge {b}% ey", "pillalu bhayapadutunnaru"] + (["andaram terrace meedaki vachesam"] if roof else []),
        "manglish": [f"phone charge {b}% maathram", "kuttikal pedichirikkunnu"] + (["ellarum terrace il kayari"] if roof else []),
        "banglish": [f"phone e {b}% charge", "baccha ra bhoy pacche"] + (["sobai chhade uthe gechi"] if roof else []),
    }[lang])
    loc = _address(h, lang, rng) if rng.random() < 0.5 else _ward(h.ward, lang, rng)
    water = WATER_CLAUSE[lang].format(w)
    return _tidy({
        "english": f"Still waiting!! {water} now at {loc}, {extra}. Pls hurry",
        "hinglish": f"Abhi bhi koi nahi aaya!! ({loc}) {water} aa gaya, {extra}. Jaldi karo",
        "hindi": f"अभी तक कोई नहीं आया!! ({loc}) अब {water} है, {extra}। जल्दी करो",
        "tanglish": f"Innum yaarum varala!! ({loc}) ippo {water}, {extra}. Seekiram vaanga",
        "tamil": f"இன்னும் யாரும் வரல!! ({loc}) இப்போ {water}, {extra}. சீக்கிரம் வாங்க",
        "tenglish": f"Inka evaru raaledu!! ({loc}) ippudu {water} vachayi, {extra}. Tondaraga randi",
        "manglish": f"Ithuvare aarum vannilla!! ({loc}) ippol {water} aayi, {extra}. Vegam varane",
        "banglish": f"Ekhono keu aseni!! ({loc}) ekhon {water} uthe geche, {extra}. Taratari ashun",
    }[lang])


def write_safe(h, by: str, rng: random.Random) -> str:
    lang = h.lang
    ward = _ward(h.ward, lang, rng)
    if by == "neighbours":
        return {
            "english": f"We're safe now 🙏 our neighbour got us out on his boat. Please cancel our request ({ward}).",
            "hinglish": f"Ab hum safe hain 🙏 padosiyon ne apni boat se nikal liya. Request cancel kar do ({ward}).",
            "hindi": f"हम अब सुरक्षित हैं 🙏 पड़ोसी अपनी नाव से निकाल ले गए। हमारी रिक्वेस्ट हटा दो ({ward})।",
            "tanglish": f"Ippo naanga safe 🙏 neighbours boat la kootitu ponanga. Request cancel pannidunga ({ward}).",
            "tamil": f"நாங்க இப்போ பாதுகாப்பா இருக்கோம் 🙏 பக்கத்து வீட்டுக்காரங்க படகுல கூட்டிட்டு போனாங்க. எங்க ரிக்வெஸ்ட் கேன்சல் பண்ணுங்க ({ward}).",
            "tenglish": f"Memu ippudu safe ga unnam 🙏 pakkinti vallu boat lo teesukellaru. Maa request cancel cheyyandi ({ward}).",
            "manglish": f"Njangal ippol safe aanu 🙏 ayalkkar boat il kondupoyi. Njangalude request cancel cheyyane ({ward}).",
            "banglish": f"Amra ekhon safe 🙏 protibeshi nouka kore niye geche. Amader request ta cancel korun ({ward}).",
        }[lang]
    kin = KIN["english"][h.kin]
    return rng.choice([f"Thank you so much rescue team!! My {kin} from {h.ward} are at the relief camp now ❤️",
                       f"Got the call, my {kin} reached the camp safely. God bless the boat team 🙏"])
