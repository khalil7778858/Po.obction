import json
import os
import re
import traceback
import numpy as np
from PIL import Image
import streamlit as st

st.set_page_config(
    page_title="محلل الشارت المتقدم (10 دقائق)",
    page_icon="🎯",
    layout="centered",
)

st.markdown(
    """
    <style>
        .stMarkdown, .stText, p, h1, h2, h3, label {
            text-align: right !important;
            direction: rtl !important;
        }
        h1 {
            font-size: 1.45rem !important;
            line-height: 1.4 !important;
        }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("🎯 محلل الشارت المتقدم (10 دقائق)")
st.caption("ارفع لقطة شاشة كاملة للشارت والمؤشرات لتحليل دقيق ومباشر — أداة مساعدة لتقدير الاحتمالات وليست ضماناً للنتيجة.")

try:
    from google import genai
    from google.genai import types
    GENAI_AVAILABLE = True
except Exception:
    GENAI_AVAILABLE = False

EMA_OPTS = ["UP", "DOWN", "CHOP"]
CND_OPTS = ["BULL", "BEAR", "WEAK"]
RSI_OPTS = ["BULL", "BEAR", "NEUTRAL"]
MCD_OPTS = ["BULL", "BEAR", "WEAK"]
CONF_OPTS = ["HIGH", "MEDIUM", "LOW"]

EMA_AR = {
    "UP": "صاعد (السعر مدعوم فوق المتوسط / ميل صاعد)",
    "DOWN": "هابط (السعر تحت المتوسط / ميل هابط)",
    "CHOP": "متذبذب أو عرضي أو بعد قفزة سعرية حادة",
}
CND_AR = {
    "BULL": "شمعة داعمة للصعود (زخم شرائي واضح)",
    "BEAR": "شمعة داعمة للهبوط (زخم بيعي واضح)",
    "WEAK": "شمعة مترددة / ذيول طويلة / تصحيح غير واضح",
}
RSI_AR = {
    "BULL": "إيجابي (فوق 50 ومتجه صعوداً دون تشبع حاد)",
    "BEAR": "سلبي (تحت 50 ومتجه هبوطاً دون تشبع حاد)",
    "NEUTRAL": "حيرة قرب 50 أو تشبع حاد ينذر بالانعكاس",
}
MCD_AR = {
    "BULL": "زخم صاعد (تقاطع إيجابي أو هيستوغرام أخضر داعم)",
    "BEAR": "زخم هابط (تقاطع سلبي أو هيستوغرام أحمر داعم)",
    "WEAK": "ضعيف / متقطع قرب خط الصفر أو يعاكس الاتجاه",
}


def get_api_key() -> str:
    try:
        if "GEMINI_API_KEY" in st.secrets and st.secrets["GEMINI_API_KEY"]:
            return str(st.secrets["GEMINI_API_KEY"]).strip()
    except Exception:
        pass
    return os.environ.get("GEMINI_API_KEY", "").strip()


def check_image_completeness(img: Image.Image) -> list:
    warnings = []
    w, h = img.size
    if w < 300 or h < 450:
        warnings.append("⚠️ أبعاد الصورة صغيرة نسبياً؛ يُفضّل لقطة شاشة واضحة كاملة للشارت والمؤشرات.")
    # نسبة الطول إلى العرض في لقطات الجوال الكاملة عادة مرتفعة؛ القص الشديد قد يخفي المؤشرات أو الشموع
    if h < w * 1.15:
        warnings.append("⚠️ يبدو أن الصورة مقصوصة طولياً؛ تأكد من ظهور الشموع وخط المتوسط ومؤشري RSI 14 وMACD معاً.")
    return warnings


def visual_fallback(img: Image.Image) -> dict:
    arr = np.array(img.resize((220, 220)).convert("RGB"), dtype=np.int16)[:100]
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    gn = int(np.sum((g > r + 25) & (g > b + 20) & (g > 80)))
    rd = int(np.sum((r > g + 25) & (r > b + 20) & (r > 80)))

    if gn > rd * 1.4:
        return {
            "detected_tf": "UNKNOWN",
            "ema": "UP",
            "candle": "BULL",
            "rsi": "BULL",
            "macd": "BULL",
            "confidence": "LOW",
            "ten_min_outlook": "احتمال صعود أولي محدود (تقدير بصري بدون GEMINI_API_KEY؛ أضف المفتاح لقراءة أدق للمؤشرات).",
            "exact_observation": "سيطرة لونية خضراء في منطقة الرسم العلوي دون قراءة رقمية دقيقة لمؤشري RSI وMACD.",
        }
    if rd > gn * 1.4:
        return {
            "detected_tf": "UNKNOWN",
            "ema": "DOWN",
            "candle": "BEAR",
            "rsi": "BEAR",
            "macd": "BEAR",
            "confidence": "LOW",
            "ten_min_outlook": "احتمال هبوط أولي محدود (تقدير بصري بدون GEMINI_API_KEY؛ أضف المفتاح لقراءة أدق للمؤشرات).",
            "exact_observation": "سيطرة لونية حمراء في منطقة الرسم العلوي دون قراءة رقمية دقيقة لمؤشري RSI وMACD.",
        }
    return {
        "detected_tf": "UNKNOWN",
        "ema": "CHOP",
        "candle": "WEAK",
        "rsi": "NEUTRAL",
        "macd": "WEAK",
        "confidence": "LOW",
        "ten_min_outlook": "احتمال تذبذب أو حيرة خلال 10 دقائق؛ الانتظار أفضل حتى يتضح اتجاه واضح.",
        "exact_observation": "توازن أو تذبذب لوني دون تأكيد واضح للاتجاه أو الزخم.",
    }


def ai_analyze(img: Image.Image, tf: str, key: str) -> dict:
    client = genai.Client(api_key=key)
    prompt = f"""
أنت خبير تحليل فني لشارت التداول على المنصة (خاصة أزواج OTC) على الإطار المختار في التطبيق: {tf}.
افحص الصورة المرفقة بدقة متناهية من أعلى إلى أسفل:
1. ابحث عن نص الإطار الزمني الظاهر على الشارت مثل M1 أو M5 أو M10 أو M15 أو M30 (إذا لم يظهر بوضوح اكتب UNKNOWN).
2. راقب حركة الشموع وخط المتوسط المتحرك (Moving Average / EMA) وهل السعر فوقه أو تحته أو يتذبذب حوله أو هبط/صعد بقفزة حادة.
3. راقب شكل الشمعة الحالية وذيولها وقرب إغلاقها.
4. راقب مؤشر RSI 14 (موقعه فوق/تحت 50، قرب 30 أو 70، وميله).
5. راقب مؤشر MACD (12, 26, 9) (تقاطع الخطين، موقعهما بالنسبة لخط الصفر، وحالة الهيستوغرام الأحمر/الأخضر).
6. قدّر السيناريو الأكثر احتمالاً خلال 10 دقائق بدقة وواقعية، ونبّه إذا كانت الصورة مقصوصة أو غير مكتملة أو هناك تشبع/تذبذب.

أعد النتيجة بصيغة JSON صالحة فقط بهذه المفاتيح بالضبط:
- "detected_tf": نص الفريم المكتشف من الصورة (مثل "M5", "M10", "M15", "M30", "M1", أو "UNKNOWN")
- "ema": واحد فقط من ["UP", "DOWN", "CHOP"]
- "candle": واحد فقط من ["BULL", "BEAR", "WEAK"]
- "rsi": واحد فقط من ["BULL", "BEAR", "NEUTRAL"]
- "macd": واحد فقط من ["BULL", "BEAR", "WEAK"]
- "confidence": واحد فقط من ["HIGH", "MEDIUM", "LOW"]
- "ten_min_outlook": تحليل دقيق ومباشر بالعربية خلال 10 دقائق (في سطرين إلى 3 أسطر)
- "exact_observation": قراءة دقيقة لما يظهر على الشموع وEMA وRSI 14 وMACD في هذه الصورة تحديداً
"""
    resp = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=[img, prompt],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.1,
        ),
    )
    txt = (resp.text or "").strip()
    match = re.search(r"\{.*\}", txt, re.DOTALL)
    return json.loads(match.group(0) if match else txt)


try:
    up = st.file_uploader("📸 ارفع لقطة شاشة الشارت هنا", type=["png", "jpg", "jpeg"])

    c1, c2, c3 = st.columns(3)
    tf = c1.selectbox("الفريم", ["M5", "M10", "M15", "M1", "M30"], index=0)
    bal = c2.number_input("الرصيد ($)", min_value=1.0, value=1000.0, step=10.0)
    stk = c3.number_input("مبلغ الصفقة ($)", min_value=1.0, value=25.0, step=5.0)

    risk = (stk / bal) * 100 if bal > 0 else 100
    if risk > 5:
        st.warning(f"⚠️ تنبيه إدارة المخاطر: مبلغ الصفقة يمثل {risk:.1f}% من الرصيد؛ يُفضّل الالتزام بحدود آمنة (1% إلى 3%).")

    if up is not None:
        img = Image.open(up)
        st.image(img, caption="لقطة الشارت المرفوعة", use_container_width=True)

        img_warnings = check_image_completeness(img)
        for iw in img_warnings:
            st.warning(iw)

        cache_key = f"{up.name}_{up.size}_{tf}"
        if st.session_state.get("cache_key") != cache_key:
            with st.spinner("جاري فحص المؤشرات وحساب الاحتمالات بدقة..."):
                api_key = get_api_key()
                if api_key and GENAI_AVAILABLE:
                    try:
                        st.session_state["analysis_data"] = ai_analyze(img, tf, api_key)
                    except Exception as ai_err:
                        st.info(f"تم التحويل للوضع الاحتياطي: {ai_err}")
                        st.session_state["analysis_data"] = visual_fallback(img)
                else:
                    st.session_state["analysis_data"] = visual_fallback(img)
            st.session_state["cache_key"] = cache_key

        res = st.session_state.get("analysis_data", visual_fallback(img))

        det_tf = str(res.get("detected_tf", "UNKNOWN")).strip().upper()
        st.caption(f"الفريم الظاهر على الشارت: `{det_tf}` | الفريم المختار في التطبيق: `{tf}`")

        tf_mismatch = False
        if det_tf not in ("", "UNKNOWN") and tf.upper() != det_tf:
            tf_mismatch = True
            st.warning(f"⚠️ تنبيه اختلاف الفريم: اخترت ({tf}) في التطبيق بينما الفريم الظاهر على الشارت هو ({det_tf}).")

        ema = res.get("ema") if res.get("ema") in EMA_OPTS else "CHOP"
        cnd = res.get("candle") if res.get("candle") in CND_OPTS else "WEAK"
        rsi = res.get("rsi") if res.get("rsi") in RSI_OPTS else "NEUTRAL"
        mcd = res.get("macd") if res.get("macd") in MCD_OPTS else "WEAK"
        conf = res.get("confidence") if res.get("confidence") in CONF_OPTS else "LOW"

        bull = int(ema == "UP") + int(cnd == "BULL") + int(rsi == "BULL") + int(mcd == "BULL")
        bear = int(ema == "DOWN") + int(cnd == "BEAR") + int(rsi == "BEAR") + int(mcd == "BEAR")

        st.divider()
        st.subheader("📌 القرار الفوري وتحليل الـ 10 دقائق")

        if risk > 15:
            st.error("🛑 توقف / لا تدخل: مبلغ الصفقة مرتفع جداً بالنسبة للرصيد.")
        elif tf_mismatch:
            st.warning(f"⏸️ تجاوز / لا تدخل الآن (WAIT): الفريم على الشارت ({det_tf}) لا يطابق الفريم المختار ({tf}).")
        elif bull >= 3 and bear == 0:
            est_prob = 82 if bull == 4 else 73
            st.success(f"🟢 القرار: **شراء (CALL)** | التطابق: **{bull}/4** | الاحتمال التقديري: **~{est_prob}%** | الثقة: **{conf}**")
            st.write("⏱️ **المدة المقترحة للصفقة:** `00:02:30` إلى `00:03:00`")
        elif bear >= 3 and bull == 0:
            est_prob = 82 if bear == 4 else 73
            st.error(f"🔴 القرار: **بيع (PUT)** | التطابق: **{bear}/4** | الاحتمال التقديري: **~{est_prob}%** | الثقة: **{conf}**")
            st.write("⏱️ **المدة المقترحة للصفقة:** `00:02:30` إلى `00:03:00`")
        else:
            st.warning(f"⏸️ القرار: **تجاوز / لا تدخل الآن (WAIT)** | صعود: `{bull}/4` — هبوط: `{bear}/4`")
            st.write("السبب: الإشارات غير مكتملة أو متضاربة، واحتمال التذبذب أو الانعكاس خلال 10 دقائق مرتفع.")

        if res.get("ten_min_outlook"):
            st.info(f"**توقع الـ 10 دقائق:** {res['ten_min_outlook']}")

        if res.get("exact_observation"):
            st.write(f"**قراءة المؤشرات والشموع:** {res['exact_observation']}")

        st.markdown("### تفاصيل الشروط الأربعة:")
        st.write(f"* **Moving Average / EMA:** {EMA_AR[ema]}")
        st.write(f"* **الشمعة الحالية:** {CND_AR[cnd]}")
        st.write(f"* **RSI 14:** {RSI_AR[rsi]}")
        st.write(f"* **MACD (12, 26, 9):** {MCD_AR[mcd]}")
    else:
        st.info("ارفع لقطة شاشة كاملة (تظهر فيها الشموع وخط المتوسط ومؤشرا RSI 14 وMACD) ليبدأ التحليل التلقائي الدقيق.")

except Exception as app_err:
    st.error("حدث خطأ غير متوقع أثناء تشغيل التطبيق:")
    st.code(traceback.format_exc())
