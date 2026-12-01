import streamlit as st
from components.alert_theme import apply_alert_theme


LOGIN_CSS = """
<style>
html,body{margin:0!important;padding:0!important;overflow-x:hidden!important}
.stApp{min-height:100vh;background:linear-gradient(180deg,#f4f9fa 0%,#fff 100%)!important}
header[data-testid="stHeader"],[data-testid="stSidebar"]{display:none!important}
[data-testid="stMain"]{padding:0!important}
[data-testid="stMainBlockContainer"],.block-container{box-sizing:border-box;width:100%!important;max-width:560px!important;margin:0 auto!important;padding:20px 20px 28px!important}
[data-testid="stVerticalBlock"]{gap:12px}
.aq-login-header{width:100%;margin:0 auto;text-align:center}
.aq-login-logo{display:block;width:130px;height:130px;margin:0 auto 2px;object-fit:contain}
.aq-eyebrow{margin-bottom:7px;color:#007c78;font-size:11px;font-weight:800;letter-spacing:2px;text-transform:uppercase}
.aq-title{margin:0;color:#0b3958;font-size:clamp(30px,4vw,40px);font-weight:800;line-height:1.15;letter-spacing:-1px}
.aq-description{margin:9px auto 15px;color:#567184;font-size:14px;line-height:1.5}
.stButton,.stLinkButton{width:100%}
.stButton button,.stLinkButton a{box-sizing:border-box;width:100%;height:auto!important;min-height:44px;padding:7px 10px;border:1px solid #cadce4!important;border-radius:10px!important;color:#28516a!important;background:#fff!important;font-size:12px!important;font-weight:700!important;white-space:normal!important;text-overflow:clip!important;overflow:visible!important;overflow-wrap:anywhere!important;line-height:1.25;text-align:center}
.stButton button :is(p,span,div),.stLinkButton a :is(p,span,div){max-width:100%!important;white-space:normal!important;text-overflow:clip!important;overflow:visible!important;overflow-wrap:anywhere!important;word-break:normal!important;line-height:1.25!important}
.stButton button:hover,.stLinkButton a:hover{border-color:#83cbd0!important;color:#007780!important;background:#f4fbfb!important}
[data-testid="stForm"]{box-sizing:border-box;width:100%;margin:0;padding:22px 24px;border:1px solid #d6e4e9!important;border-radius:18px!important;background:#fff!important;box-shadow:0 12px 32px rgba(9,54,75,.07)}
.stTextInput label{color:#284c63!important;font-size:13px!important;font-weight:700!important}
.stTextInput input{min-height:49px!important;padding:0 15px!important;border:1px solid #d3e1e7!important;border-radius:10px!important;color:#173a50!important;background:#fbfdfe!important;font-size:14px!important}
.stTextInput input::placeholder{color:#5b7486!important;-webkit-text-fill-color:#5b7486!important;opacity:1!important}
.stTextInput input:focus{border-color:#087b82!important;outline:2px solid #087b82!important;outline-offset:1px!important;box-shadow:0 0 0 3px rgba(0,168,175,.08)!important}
[data-testid="stFormSubmitButton"],[data-testid="stFormSubmitButton"] button{width:100%!important}
[data-testid="stFormSubmitButton"] button{min-height:50px!important;margin-top:4px;border:none!important;border-radius:11px!important;color:#fff!important;background:linear-gradient(135deg,#087ead,#087f86)!important;font-size:15px!important;font-weight:800!important}
[data-testid="stFormSubmitButton"] button *{color:#fff!important}
[data-testid="stAlert"]{box-sizing:border-box;max-width:100%;margin:0 auto}
@media(max-width:600px){[data-testid="stMainBlockContainer"],.block-container{padding:14px 16px 22px!important}.aq-login-logo{width:110px;height:110px}.aq-description{font-size:13px}[data-testid="stForm"]{padding:18px 16px}.st-key-customer_login_secondary_actions [data-testid="stHorizontalBlock"]{display:grid!important;grid-template-columns:repeat(2,minmax(0,1fr))!important;gap:8px!important;align-items:stretch!important}.st-key-customer_login_secondary_actions [data-testid="stColumn"]{box-sizing:border-box!important;width:auto!important;min-width:0!important;flex:none!important;padding:0!important}.st-key-customer_login_secondary_actions [data-testid="stColumn"]:first-child{grid-column:1/-1}.stButton button,.stLinkButton a{font-size:12px!important}}
</style>
"""

def render_public_login_header(logo_data: str, eyebrow: str, title: str, description: str) -> None:
    apply_alert_theme()
    st.html(
        f"""{LOGIN_CSS}
        <div class="aq-login-header">
          <img src="{logo_data}" class="aq-login-logo" alt="AquaLoad Logo">
          <div class="aq-eyebrow">{eyebrow}</div>
          <div class="aq-title">{title}</div>
          <div class="aq-description">{description}</div>
        </div>
        """
    )
