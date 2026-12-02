import json
import os
import re
import traceback
import numpy as np
from PIL import Image
import streamlit as st

st.set_page_config(
    page_title="فلتر القنص المشدد (MACD + RSI + CCI)",
    page_icon="🛡️",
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
            font-size: 1.35rem !important;
            line-height: 1.4 !important;
        }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("🛡️ فلتر القنص المشدد (MACD + RSI + CCI)")
st.caption("استبعاد تام لمناطق التشبع (±200 و 70/30) ومناطق الحيرة (قرب 50 و 0) — الدخول في الزخم الصافي فقط.")

try:
    from google import genai
    from google.genai import types
    GENAI_AVAILABLE = True
except Exception:
    GENAI_AVAILABLE = False

SIG_OPTS = ["BULL", "BEAR", "NONE"]

MACD_AR = {
    "BULL": "✅ متحقق صعوداً: تقاطع إيجابي وزخم هيستوغرام صاعد واضح",
    "BEAR": "✅ متحقق هبوطاً: تقاطع سلبي وزخم هيستوغرام هابط واضح",
    "NONE": "❌ مرفوض: تداخل خطوط، ضعف زخم، أو تعارض مع الاتجاه",
}
RSI_AR = {
    "BULL": "✅ متحقق صعوداً: في المنطقة الذهبية (53 إلى 66) بعيداً عن الحيرة والتشبع",
    "BEAR": "✅ متحقق هبوطاً: في المنطقة الذهبية (34 إلى 47) بعيداً عن الحيرة والتشبع",
    "NONE": "❌ مرفوض: قريب جداً من خط 50 (تذبذب) أو تجاوز 67/33 (تشبع خطر)",
}
CCI_AR = {
    "BULL": "✅ متحقق صعوداً: زخم صافي (+40 إلى +165) بعيداً عن الصفر والتشبع +200",
    "BEAR": "✅ متحقق هبوطاً: زخم صافي (-40 إلى -165) بعيداً عن الصفر والتشبع -200",
    "NONE": "❌ مرفوض: محصور قرب الصفر (±35) أو دخل منطقة الانعكاس المتطرف (±170)",
}


def get_api_key() -> str:
    try:
        if "GEMINI_API_KEY" in st.secrets and st.secrets["GEMINI_API_KEY"]:
            return str(st.secrets["GEMINI_API_KEY"]).strip()
    except Exception:
        pass
    return os.environ.get("GEMINI_API_KEY", "").strip()


def visual_fallback(img: Image.Image) -> dict:
    arr = np.array(img.resize((240, 240)).convert("RGB"), dtype=np.int16)
    low = arr[100:215, 15:220]
    lr, lg, lb = low[:, :, 0], low[:, :, 1], low[:, :, 2]
    g_pts = int(np.sum((lg > lr + 25) & (lg > lb + 20) & (lg > 80)))
    r_pts = int(np.sum((lr > lg + 25) & (lr > lb + 20) & (lr > 80)))

    if g_pts > r_pts * 1.6 and g_pts > 140:
        return {
            "detected_tf": "UNKNOWN",
            "macd": "BULL",
            "rsi": "BULL",
            "cci": "BULL",
            "reject_reason": "",
            "summary": "توافق بصري أولي في الزخم الصاعد (تأكد من مستويات التشبع يدوياً لعدم تفعيل الذكاء الاصطناعي).",
        }
    if r_pts > g_pts * 1.6 and r_pts > 140:
        return {
            "detected_tf": "UNKNOWN",
            "macd": "BEAR",
            "rsi": "BEAR",
            "cci": "BEAR",
            "reject_reason": "",
            "summary": "توافق بصري أولي في الزخم الهابط (تأكد من مستويات التشبع يدوياً لعدم تفعيل الذكاء الاصطناعي).",
        }
    return {
        "detected_tf": "UNKNOWN",
        "macd": "NONE",
        "rsi": "NONE",
        "cci": "NONE",
        "reject_reason": "المؤشرات غير واضحة أو متذبذبة في الفحص البصري المبدئي.",
        "summary": "تم رفض الإشارة لعدم وجود سيطرة واضحة للزخم بعيداً عن التذبذب.",
    }


def ai_analyze(img: Image.Image, tf: str, key: str) -> dict:
    client = genai.Client(api_key=key)
    prompt = f"""
أنت محلل فني شديد الصرامة مهمتك حماية المتداول من الإشارات الكاذبة والتشبع السعري على إطار ({tf}).
افحص المؤشرات الثلاثة في الصورة وطبق هذه القواعد الصارمة دون أي تساهل:

1. مؤشر MACD (12, 26, 9):
   - "BULL": فقط إذا كان الخط الأخضر/السريع فوق الأحمر/البطيء بزاوية صعود واضحة والهيستوغرام أخضر متزايد أو يدعم الصعود.
   - "BEAR": فقط إذا كان الخط الأخضر/السريع تحت الأحمر/البطيء بزاوية هبوط واضحة والهيستوغرام أحمر متزايد أو يدعم الهبوط.
   - "NONE": إذا كانت الخطوط متلاصقة، مسطحة، أو يتقلص الهيستوغرام بشكل ينذر بانعكاس.

2. مؤشر RSI 14 (فلتر المنطقة الذهبية):
   - "BULL": فقط إذا كان الخط بين مستوى 53 و 66 ومتجهاً للأعلى. (ارفض فوراً واجعله NONE إذا كان بين 47 و 53 بسبب التذبذب قرب خط المنتصف، أو إذا وصل/تجاوز 67 بسبب التشبع الشرائي قرب 70).
   - "BEAR": فقط إذا كان الخط بين مستوى 34 و 47 ومتجهاً للأسفل. (ارفض فوراً واجعله NONE إذا كان بين 47 و 53، أو إذا وصل/هبط تحت 33 بسبب التشبع البيعي قرب 30).
   - "NONE": أي حالة خارج النطاق الذهبي أو عند تسطح الخط.

3. مؤشر CCI 20 (فلتر الزخم الصافي):
   - "BULL": فقط إذا كان الخط صاعداً ومحصوراً تقريباً بين +40 و +165. (ارفض فوراً واجعله NONE إذا كان متذبذباً قرب الصفر بين -35 و +35، أو إذا اخترق +170 واقترب من +200 حيث يبدأ التشبع المفرط والارتداد العكسي).
   - "BEAR": فقط إذا كان هابطاً ومحصوراً تقريباً بين -40 و -165. (ارفض فوراً واجعله NONE إذا كان قرب الصفر بين -35 و +35، أو إذا كسر -170 واقترب من -200).
   - "NONE": أي حالة تذبذب أو تشبع متطرف أو انحناء عكسي في طرف الخط.

أعد النتيجة بصيغة JSON صالحة فقط بهذه المفاتيح:
- "detected_tf": نص الفريم الظاهر على الشارت مثل "M5", "M10", "M15", "M30", "M1", أو "UNKNOWN"
- "macd": واحد فقط من ["BULL", "BEAR", "NONE"]
- "rsi": واحد فقط من ["BULL", "BEAR", "NONE"]
- "cci": واحد فقط من ["BULL", "BEAR", "NONE"]
- "reject_reason": إذا كان أي مؤشر NONE، اذكر السبب الدقيق بالعربية (مثلاً: "CCI وصل للتشبع فوق +170" أو "RSI قريب جداً من خط 50")، وإذا تحققت الثلاثة اتركه فارغاً ""
- "summary": قراءة رقمية وبصرية دقيقة لمكان كل مؤشر في الصورة بالعربية
"""
    resp = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=[img, prompt],
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.05,
        ),
    )
    txt = (resp.text or "").strip()
    match = re.search(r"\{.*\}", txt, re.DOTALL)
    return json.loads(match.group(0) if match else txt)


try:
    up = st.file_uploader("📸 ارفع لقطة الشارت (MACD + RSI 14 + CCI 20)", type=["png", "jpg", "jpeg"])

    c1, c2, c3 = st.columns(3)
    tf = c1.selectbox("الفريم", ["M5", "M10", "M15", "M1", "M30"], index=0)
    bal = c2.number_input("الرصيد ($)", min_value=1.0, value=1000.0, step=10.0)
    stk = c3.number_input("مبلغ الصفقة ($)", min_value=1.0, value=25.0, step=5.0)

    risk = (stk / bal) * 100 if bal > 0 else 100
    if risk > 5:
        st.warning(f"⚠️ تنبيه إدارة المخاطر: مبلغ الصفقة يمثل {risk:.1f}% من الرصيد؛ يُفضّل الالتزام بـ 1% إلى 3%.")

    if up is not None:
        img = Image.open(up)
        st.image(img, caption="لقطة الشارت المرفوعة", width="stretch")

        cache_key = f"{up.name}_{up.size}_{tf}_strict3"
        if st.session_state.get("cache_key") != cache_key:
            with st.spinner("جاري فحص المناطق الذهبية واستبعاد التشبع والتذبذب..."):
                api_key = get_api_key()
                if api_key and GENAI_AVAILABLE:
                    try:
                        st.session_state["strict_data"] = ai_analyze(img, tf, api_key)
                    except Exception:
                        st.session_state["strict_data"] = visual_fallback(img)
                else:
                    st.session_state["strict_data"] = visual_fallback(img)
            st.session_state["cache_key"] = cache_key

        res = st.session_state.get("strict_data", visual_fallback(img))

        det_tf = str(res.get("detected_tf", "UNKNOWN")).strip().upper()
        st.caption(f"الفريم الظاهر على الشارت: `{det_tf}` | الفريم المختار: `{tf}`")

        tf_mismatch = det_tf not in ("", "UNKNOWN") and tf.upper() != det_tf
        if tf_mismatch:
            st.warning(f"⚠️ اختلاف الفريم: الشارت على ({det_tf}) وأنت مختار ({tf}).")

        mcd = res.get("macd") if res.get("macd") in SIG_OPTS else "NONE"
        rsi = res.get("rsi") if res.get("rsi") in SIG_OPTS else "NONE"
        cci = res.get("cci") if res.get("cci") in SIG_OPTS else "NONE"

        all_bull = (mcd == "BULL") and (rsi == "BULL") and (cci == "BULL")
        all_bear = (mcd == "BEAR") and (rsi == "BEAR") and (cci == "BEAR")

        st.divider()
        st.subheader("🛡️ قرار الفلتر المشدد")

        if risk > 15:
            st.error("🛑 إيقاف الدخول: مبلغ الصفقة مرتفع جداً بالنسبة للرصيد.")
        elif tf_mismatch:
            st.warning("⏸️ تجاوز (WAIT): طابق فريم التطبيق مع فريم المنصة أولاً.")
        elif all_bull:
            st.success("🟢 إشارة قنص قوية: **شراء (CALL)** — توافق 3/3 في المنطقة الذهبية الآمنة")
            st.write("⏱️ **المدة المقترحة:** `00:02:30` إلى `00:03:00`")
        elif all_bear:
            st.error("🔴 إشارة قنص قوية: **بيع (PUT)** — توافق 3/3 في المنطقة الذهبية الآمنة")
            st.write("⏱️ **المدة المقترحة:** `00:02:30` إلى `00:03:00`")
        else:
            matched_bull = int(mcd == "BULL") + int(rsi == "BULL") + int(cci == "BULL")
            matched_bear = int(mcd == "BEAR") + int(rsi == "BEAR") + int(cci == "BEAR")
            st.warning(f"⏸️ تم حظر الدخول (**WAIT**) — صعود صالح: `{matched_bull}/3` | هبوط صالح: `{matched_bear}/3`")
            if res.get("reject_reason"):
                st.error(f"🚫 **سبب الرفض:** {res['reject_reason']}")

        if res.get("summary"):
            st.info(f"**القراءة التفصيلية:** {res['summary']}")

        st.markdown("### نتيجة فحص الشروط الثلاثة:")
        st.write(f"* **MACD (12, 26, 9):** {MACD_AR[mcd]}")
        st.write(f"* **RSI 14 (نطاق 53-66 / 34-47):** {RSI_AR[rsi]}")
        st.write(f"* **CCI 20 (نطاق ±40 إلى ±165):** {CCI_AR[cci]}")
    else:
        st.info("ارفع لقطة شاشة كاملة للمؤشرات الثلاثة لفحصها وتصفية مناطق التشبع والتذبذب.")

except Exception as app_err:
    st.error("حدث خطأ أثناء تشغيل التطبيق:")
    st.code(traceback.format_exc())
