import re
import sys
from pathlib import Path

import streamlit as st

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from bootstrap import bootstrap_app
from components.alert_theme import UI_FOUNDATION_CSS, notification_css
from components.password_feedback import render_password_feedback
from services.auth_service import validate_password_strength
from services.password_reset_service import (
    complete_password_reset,
    request_password_reset_otp,
    verify_password_reset_otp,
)


bootstrap_app()
st.set_page_config(page_title="Reset Password | AquaLoad", page_icon="🔐", layout="wide", initial_sidebar_state="collapsed")
# Recovery is an unauthenticated public flow: use its light palette without
# changing the saved appearance preference used after the next login.
st.markdown(
    f"<style>{UI_FOUNDATION_CSS}{notification_css('Light')}</style>",
    unsafe_allow_html=True,
)

if "recovery_step" not in st.session_state:
    st.session_state.recovery_step = 1
if "recovery_email" not in st.session_state:
    st.session_state.recovery_email = ""
if "recovery_verified" not in st.session_state:
    st.session_state.recovery_verified = False
if "recovery_verification_token" not in st.session_state:
    st.session_state.recovery_verification_token = None

RECOVERY_LIGHT = {
    "background": "#f4fafb", "surface": "#ffffff", "surface_soft": "#f5fbfa",
    "text": "#123b57", "muted": "#557184", "border": "#d7e5e9",
    "teal": "#087f82", "accent": "#087ead", "button_text": "#ffffff",
    "shadow": "rgba(8,57,77,.09)",
}
def _recovery_theme_css() -> str:
    """Return a light-only palette scoped to the password recovery page."""
    def tokens(palette: dict[str, str]) -> str:
        return ";".join(f"--aq-recovery-{name}:{value}" for name, value in palette.items())

    page = ".stApp:has(.st-key-aq_recovery_page)"
    theme = f"{page}{{{tokens(RECOVERY_LIGHT)}}}"

    styles = r"""
.stApp:has(.st-key-aq_recovery_page){color-scheme:light!important;min-height:100vh!important;background:radial-gradient(ellipse 34rem 17rem at -10rem -7rem,color-mix(in srgb,var(--aq-recovery-teal) 11%,transparent),transparent 72%),radial-gradient(ellipse 32rem 18rem at calc(100% + 11rem) calc(100% + 8rem),color-mix(in srgb,var(--aq-recovery-accent) 10%,transparent),transparent 72%),linear-gradient(145deg,var(--aq-recovery-background),var(--aq-recovery-surface_soft))!important;color:var(--aq-recovery-text)!important}
.stApp:has(.st-key-aq_recovery_page) :is(input,button,[role="alert"],[data-testid="stAlertContainer"]){color-scheme:light!important}
.stApp:has(.st-key-aq_recovery_page) header[data-testid="stHeader"],.stApp:has(.st-key-aq_recovery_page) [data-testid="stSidebar"]{display:none!important}
.stApp:has(.st-key-aq_recovery_page) [data-testid="stMainBlockContainer"],.stApp:has(.st-key-aq_recovery_page) .block-container{max-width:1060px!important;padding:clamp(20px,3vw,34px) clamp(16px,3vw,34px) 40px!important}
.st-key-aq_recovery_page{width:100%;max-width:100%}
.st-key-aq_recovery_page [data-testid="stHorizontalBlock"]{align-items:flex-start;gap:clamp(12px,2vw,24px)!important}
.aq-recovery-logo{display:block;width:clamp(124px,15vw,152px);height:auto;max-height:100px;margin:0 auto 12px;object-fit:contain}
.aq-recovery-layout{margin:0 auto 25px;text-align:center;max-width:650px}
.aq-eyebrow{color:var(--aq-recovery-teal);font-size:11px;font-weight:850;letter-spacing:1.9px;text-transform:uppercase}
.aq-recovery-title{margin:12px 0;color:var(--aq-recovery-text);font-size:clamp(34px,4.2vw,46px);font-weight:800;line-height:1.08;letter-spacing:-1.5px}
.aq-recovery-description{margin:0 auto;color:var(--aq-recovery-muted);font-size:15.5px;line-height:1.7;max-width:570px}
.st-key-aq_recovery_card{box-sizing:border-box!important;border:1px solid var(--aq-recovery-border)!important;border-radius:18px!important;background:var(--aq-recovery-surface)!important;box-shadow:0 18px 44px var(--aq-recovery-shadow)!important;padding:22px 24px!important}
.aq-card-top{padding:0 0 17px;border-bottom:1px solid var(--aq-recovery-border)}
.aq-card-heading{display:flex;align-items:center;gap:10px}
.aq-lock-icon{display:grid;place-items:center;flex:0 0 34px;width:34px;height:34px;border-radius:10px;background:color-mix(in srgb,var(--aq-recovery-teal) 12%,var(--aq-recovery-surface));color:var(--aq-recovery-teal);font-size:17px}
.aq-card-top h2{margin:0;color:var(--aq-recovery-text);font-size:20px;font-weight:750;line-height:1.25}
.aq-card-top p{margin:6px 0 0;color:var(--aq-recovery-muted);font-size:13px;line-height:1.5}
.aq-steps{display:grid;grid-template-columns:minmax(0,1fr) minmax(26px,.42fr) minmax(0,1fr);align-items:center;padding:18px 0 20px}
.aq-step{min-width:0;display:flex;align-items:center;gap:9px;color:var(--aq-recovery-muted);font-size:12px;font-weight:700;line-height:1.25}
.aq-step-number{display:grid;place-items:center;flex:0 0 27px;width:27px;height:27px;border:1px solid var(--aq-recovery-border);border-radius:50%;background:var(--aq-recovery-surface);color:var(--aq-recovery-muted);font-size:11px;font-weight:750}
.aq-step.is-active{color:var(--aq-recovery-teal)}
.aq-step.is-active .aq-step-number,.aq-step.is-complete .aq-step-number{border-color:var(--aq-recovery-teal);background:var(--aq-recovery-teal);color:var(--aq-recovery-button_text)}
.aq-step-line{height:1px;background:var(--aq-recovery-border);margin:0 8px}
.aq-section-title{margin:20px 0 16px;padding-left:12px;border-left:3px solid var(--aq-recovery-teal);color:var(--aq-recovery-text);font-size:22px;font-weight:750;line-height:1.25}
.st-key-aq_recovery_page [data-testid="stWidgetLabel"] p{color:var(--aq-recovery-text)!important;font-size:13px!important;font-weight:700!important}
.st-key-aq_recovery_page [data-testid="stTextInputRootElement"]{box-sizing:border-box!important;min-height:49px!important;border:1px solid var(--aq-recovery-border)!important;border-radius:10px!important;background:var(--aq-recovery-surface)!important;box-shadow:none!important}
.st-key-aq_recovery_page [data-testid="stTextInputField"]{min-height:47px!important;border:0!important;border-radius:10px!important;background:transparent!important;color:var(--aq-recovery-text)!important;-webkit-text-fill-color:var(--aq-recovery-text)!important;font-size:15px!important}
.st-key-aq_recovery_page [data-testid="stTextInputField"]::placeholder{color:var(--aq-recovery-muted)!important;-webkit-text-fill-color:var(--aq-recovery-muted)!important;opacity:.92!important}
.st-key-aq_recovery_page input:-webkit-autofill,.st-key-aq_recovery_page input:-webkit-autofill:hover,.st-key-aq_recovery_page input:-webkit-autofill:focus{-webkit-text-fill-color:var(--aq-recovery-text)!important;box-shadow:0 0 0 1000px var(--aq-recovery-surface) inset!important;caret-color:var(--aq-recovery-text)!important}
.st-key-aq_recovery_page [data-testid="stTextInputRootElement"]:focus-within{border-color:var(--aq-recovery-teal)!important;outline:3px solid color-mix(in srgb,var(--aq-recovery-teal) 22%,transparent)!important;outline-offset:1px}
.st-key-aq_recovery_page [data-testid="stTextInputIcon"],.st-key-aq_recovery_page [data-testid="stTextInputIcon"] *{color:var(--aq-recovery-muted)!important;opacity:1!important}
.st-key-aq_recovery_page [data-testid="stForm"]{padding:0!important;border:0!important;background:transparent!important;box-shadow:none!important}
.st-key-aq_recovery_page [data-testid="stFormSubmitButton"]>button,.st-key-aq_recovery_page .stButton>button{box-sizing:border-box!important;width:100%!important;min-height:50px!important;margin-top:5px!important;padding:10px 16px!important;border:0!important;border-radius:11px!important;background:linear-gradient(110deg,var(--aq-recovery-accent),var(--aq-recovery-teal))!important;color:var(--aq-recovery-button_text)!important;font-size:14px!important;font-weight:750!important;box-shadow:0 8px 18px color-mix(in srgb,var(--aq-recovery-accent) 18%,transparent)!important}
.st-key-aq_recovery_page [data-testid="stFormSubmitButton"]>button *,.st-key-aq_recovery_page .stButton>button *{color:var(--aq-recovery-button_text)!important;fill:currentColor!important;stroke:currentColor!important}
.st-key-aq_recovery_page [data-testid="stFormSubmitButton"]>button:hover,.st-key-aq_recovery_page .stButton>button:hover{filter:brightness(1.06);transform:translateY(-1px)}
.st-key-aq_recovery_page [data-testid="stFormSubmitButton"]>button:focus-visible,.st-key-aq_recovery_page .stButton>button:focus-visible{outline:3px solid var(--aq-recovery-teal)!important;outline-offset:3px!important}
.aq-field-help{margin:5px 0 13px;color:var(--aq-recovery-muted);font-size:12px;line-height:1.55}
.aq-email-display{padding:12px 14px;border:1px solid var(--aq-recovery-border);border-radius:9px;background:var(--aq-recovery-surface_soft);color:var(--aq-recovery-text);font-size:14px;font-weight:650;overflow-wrap:anywhere}
.aq-secure-note{display:flex;align-items:flex-start;gap:10px;margin-top:17px;padding:13px 14px;border:1px solid var(--aq-recovery-border);border-radius:11px;background:var(--aq-recovery-surface_soft);color:var(--aq-recovery-muted);font-size:12px;line-height:1.5}
.aq-secure-icon{display:grid;place-items:center;flex:0 0 19px;width:19px;height:19px;border:1px solid var(--aq-recovery-teal);border-radius:50%;margin-top:1px;color:var(--aq-recovery-teal);font-size:12px;font-weight:800}
.aq-secure-note strong{display:block;margin-bottom:2px;color:var(--aq-recovery-text);font-size:12.5px}
.st-key-aq_recovery_page [data-testid="stAlert"]{margin-top:10px!important}
.st-key-aq_recovery_page [data-testid="stCaptionContainer"] p{color:var(--aq-recovery-muted)!important}
@media(max-width:760px){.stApp:has(.st-key-aq_recovery_page) [data-testid="stMainBlockContainer"],.stApp:has(.st-key-aq_recovery_page) .block-container{padding:24px 16px 32px!important}.st-key-aq_recovery_card{padding:19px 18px!important}.aq-recovery-layout{margin-bottom:21px}}
@media(max-width:480px){.st-key-aq_recovery_card{padding:17px 15px!important;border-radius:15px!important}.aq-recovery-title{font-size:34px;letter-spacing:-1.1px}.aq-recovery-description{font-size:14px;line-height:1.62}.aq-steps{grid-template-columns:minmax(0,1fr) 25px minmax(0,1fr);padding:16px 0 18px}.aq-step{gap:6px;font-size:11px}.aq-step-number{flex-basis:25px;width:25px;height:25px}.aq-step-line{margin:0 5px}.aq-section-title{font-size:20px}}
"""
    return f"<style>{theme}{styles}</style>"


st.markdown(_recovery_theme_css(), unsafe_allow_html=True)

import base64
logo_data = base64.b64encode((PROJECT_DIR / "AquaLoad.png").read_bytes()).decode("ascii")

RECOVERY_INTRO = f"""
<img src="data:image/png;base64,{logo_data}" class="aq-recovery-logo" alt="AquaLoad logo">
<section class="aq-recovery-layout">
  <div class="aq-recovery-intro">
    <div class="aq-eyebrow">Account recovery</div>
    <h1 class="aq-recovery-title">Reset your password securely.</h1>
    <p class="aq-recovery-description">Enter the email address registered to your AquaLoad account. We will use a one-time passcode to confirm that you own the account before a new password can be set.</p>
  </div>
</section>
"""


def _steps_html(step: int) -> None:
    first_state = "is-complete" if step == 2 else "is-active"
    second_state = "is-active" if step == 2 else ""
    st.html(f'''
    <div class="aq-steps" aria-label="Password recovery step {step} of 2">
      <div class="aq-step {first_state}"><span class="aq-step-number">1</span><span>Email</span></div>
      <span class="aq-step-line" aria-hidden="true"></span>
      <div class="aq-step {second_state}"><span class="aq-step-number">2</span><span>Verify &amp; reset</span></div>
    </div>
    ''')


@st.fragment
def recovery_workspace():
    with st.container(key="aq_recovery_card"):
        st.html('''<div class="aq-card-top"><div class="aq-card-heading"><span class="aq-lock-icon" aria-hidden="true">🔒</span><h2>Password recovery</h2></div><p>Complete the two short steps to regain access.</p></div>''')
        _steps_html(st.session_state.recovery_step)
        if st.session_state.recovery_step == 1:
            st.html('<h3 class="aq-section-title">Confirm your email</h3>')
            with st.form("recovery_email_form", enter_to_submit=False, clear_on_submit=False, border=False):
                email = st.text_input("Email address", value=st.session_state.recovery_email, placeholder="name@example.com", autocomplete="email", icon=":material/mail:")
                st.html('<div class="aq-field-help">Use the email address registered to your AquaLoad account.</div>')
                request_clicked = st.form_submit_button("Request one-time passcode", type="primary", use_container_width=True, icon=":material/send:")
            if request_clicked:
                if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email.strip()):
                    st.error("Enter a valid email address to continue.")
                else:
                    ok, message = request_password_reset_otp(email)
                    if ok:
                        st.session_state.recovery_email = email.strip().lower()
                        st.session_state.recovery_step = 2
                        st.session_state.recovery_verified = False
                        st.session_state.recovery_verification_token = None
                        st.success(message)
                        st.rerun(scope="app")
                    else:
                        st.error(message)
            st.html('''<div class="aq-secure-note"><span class="aq-secure-icon" aria-hidden="true">✓</span><span><strong>Secure email verification</strong>Your password can only be changed after the email passcode is verified.</span></div>''')
        else:
            st.html('<h3 class="aq-section-title">Verify your email</h3>')
            st.html(f'<div class="aq-email-display">{st.session_state.recovery_email}</div>')
            if not st.session_state.recovery_verified:
                st.caption("Enter the six-digit passcode sent to this email address.")
                with st.form("recovery_otp_form", enter_to_submit=False, clear_on_submit=False, border=False):
                    otp = st.text_input("One-time passcode", placeholder="Enter the 6-digit code", max_chars=6, autocomplete="one-time-code")
                    verify_clicked = st.form_submit_button("Verify passcode", type="primary", use_container_width=True)
                if verify_clicked:
                    ok, message, token = verify_password_reset_otp(st.session_state.recovery_email, otp)
                    if ok:
                        st.session_state.recovery_verified = True
                        st.session_state.recovery_verification_token = token
                        st.success(message)
                        st.rerun(scope="app")
                    else:
                        st.error(message)
            else:
                st.success("Email verified. Create your new password below.")
                with st.form("recovery_reset_form", enter_to_submit=False, clear_on_submit=False, border=False):
                    new_password = st.text_input("New password", type="password", placeholder="Create a strong password", autocomplete="new-password")
                    confirm_password = st.text_input("Confirm new password", type="password", placeholder="Enter the password again", autocomplete="new-password")
                    reset_clicked = st.form_submit_button("Reset password", type="primary", use_container_width=True)
                if reset_clicked:
                    render_password_feedback(new_password)
                    if new_password != confirm_password:
                        st.error("Passwords do not match.")
                    else:
                        ok, message = complete_password_reset(
                            st.session_state.recovery_email,
                            st.session_state.recovery_verification_token,
                            new_password,
                        )
                        if ok:
                            st.session_state.recovery_step = 1
                            st.session_state.recovery_email = ""
                            st.session_state.recovery_verified = False
                            st.session_state.recovery_verification_token = None
                            st.session_state.password_reset_success = message
                            st.switch_page("pages/customer_login.py")
                        else:
                            st.error(message)
            if st.button("Use a different email", use_container_width=True):
                st.session_state.recovery_step = 1
                st.session_state.recovery_verified = False
                st.session_state.recovery_verification_token = None
                st.rerun(scope="app")
            st.html('''<div class="aq-secure-note"><span class="aq-secure-icon" aria-hidden="true">✓</span><span><strong>Secure email verification</strong>Your password can only be changed after the email passcode is verified.</span></div>''')

with st.container(key="aq_recovery_page"):
    left, centre, right = st.columns([1, 2.15, 1])
    with centre:
        st.html(RECOVERY_INTRO)
        recovery_workspace()
