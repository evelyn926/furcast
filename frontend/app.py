"""FurCast Streamlit page (Task 2e).

Uses the FurCast API:
  - Predict tab    -> POST /predict  (form with the pet's details)
  - Assistant tab  -> POST /agent    (chat with the FurCast agent)
  - Sidebar        -> GET  /history  (search the assessments saved by the agent)

The API address is read from the API_URL environment variable.
Run locally (from the frontend folder):  streamlit run app.py
"""

import os

import pandas as pd
import requests
import streamlit as st

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000").rstrip("/")

# Readable choices shown in the form, translated to the PetFinder.my codes used by /predict
PET_TYPES = {"Dog": 1, "Cat": 2}
GENDERS = {"Male": 1, "Female": 2, "Mixed (group of pets)": 3}
BREEDS = {   # the 10 breeds the model knows; any other breed is treated as "Other"
    "Mixed Breed": 307, "Domestic Short Hair": 266, "Domestic Medium Hair": 265, "Tabby": 299,
    "Domestic Long Hair": 264, "Siamese": 292, "Persian": 285, "Labrador Retriever": 141,
    "Shih Tzu": 205, "Poodle": 179, "Other": 0,
}
COLORS = {"Black": 1, "Brown": 2, "Golden": 3, "Yellow": 4, "Cream": 5, "Gray": 6, "White": 7}
SIZES = {"Small": 1, "Medium": 2, "Large": 3, "Extra large": 4}
FUR_LENGTHS = {"Short": 1, "Medium": 2, "Long": 3}
YES_NO = {"Yes": 1, "No": 2, "Not sure": 3}
HEALTH = {"Healthy": 1, "Minor injury": 2, "Serious injury": 3}
STATES = {
    "Johor": 41336, "Kedah": 41325, "Kelantan": 41367, "Kuala Lumpur": 41401, "Labuan": 41415,
    "Melaka": 41324, "Negeri Sembilan": 41332, "Pahang": 41335, "Perak": 41330, "Perlis": 41380,
    "Pulau Pinang": 41327, "Sabah": 41345, "Sarawak": 41342, "Selangor": 41326, "Terengganu": 41361,
}
SPEED_ADVICE = {
    0: "Very fast: likely adopted on the day it is listed.",
    1: "Fast: likely adopted within the first week.",
    2: "Moderate: likely adopted within the first month.",
    3: "Slow: likely adopted within 2 to 3 months.",
    4: "At risk: may not be adopted after 100 days. Consider better photos, a video, a longer description "
       "or promoting this pet. The Assistant tab can suggest ideas.",
}


def call_api(method: str, path: str, **kwargs):
    """Call the FurCast API. Returns the JSON result, or None after showing an error."""
    try:
        response = requests.request(method, f"{API_URL}{path}", timeout=300, **kwargs)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.ConnectionError:
        st.error(f"Cannot reach the FurCast API at {API_URL}. Is the backend running?")
    except requests.exceptions.HTTPError:
        detail = response.json().get("detail", response.text) if response.content else response.reason
        st.error(f"The API returned an error ({response.status_code}): {detail}")
    except requests.exceptions.Timeout:
        st.error("The API took too long to answer. Please try again.")
    return None


st.set_page_config(page_title="FurCast", page_icon="🐾", layout="wide")
st.title("🐾 FurCast: AI Adoption Advisor for Animal Shelters")
st.caption("Predict how quickly a pet will be adopted, get advice from animal-welfare guidelines, "
           "and keep a record of assessments.")

# ------------------------------------------------------------------ Sidebar: saved assessments
with st.sidebar:
    st.header("🗂️ Saved assessments")
    st.caption("Pets assessed and saved by the Assistant, newest first.")
    search = st.text_input("Search", placeholder="Search by name, breed or keyword", label_visibility="collapsed")
    try:
        response = requests.get(f"{API_URL}/history", params={"limit": 50, "search": search}, timeout=10)
        response.raise_for_status()
        records = response.json()
    except requests.exceptions.RequestException:
        records = None
        st.warning("Cannot load the assessments: the API is not reachable.")
    if records == []:
        st.info("No matching assessments." if search else "No assessments yet. Ask the Assistant to save one.")
    for record in records or []:
        label = " · ".join(part for part in [record["created_at"][:10], record.get("pet_name") or record["pet_summary"],
                                             record.get("breed")] if part)
        if st.button(label, key=f"record_{record['_id']}", width="stretch"):
            st.session_state.selected = record

    st.divider()
    developer_view = st.toggle("Developer view", help="Show which tools the Assistant used for each reply")
    with st.expander("System status"):
        try:
            health = requests.get(f"{API_URL}/health", timeout=5).json()
            st.success("API is running")
            st.write(f"Model loaded: {'yes' if health.get('model_loaded') else 'no'}")
            st.write(f"Knowledge-base passages: {health.get('knowledge_base_chunks')}")
        except requests.exceptions.RequestException:
            st.warning("API not reachable yet. If you just started it, wait a minute and refresh.")
        st.caption(f"API address: {API_URL}")

# The assessment clicked in the sidebar is shown above the tabs
selected = st.session_state.get("selected")
if selected:
    with st.container(border=True):
        top_left, top_right = st.columns([6, 1])
        title = " · ".join(part for part in [selected.get("pet_name"), selected.get("breed")] if part)
        top_left.subheader(f"🗂️ {title or selected['pet_summary']}")
        if top_right.button("Close", key="close_selected"):
            st.session_state.selected = None
            st.rerun()
        st.caption(f"{selected['pet_summary']} · saved at {selected['created_at']} (UTC)")
        if selected.get("pet_details"):
            st.write(f"**Pet details:** {selected['pet_details']}")
        st.write(f"**Prediction:** class {selected['adoption_speed']} ({selected['prediction_label']})")
        st.markdown(f"**Advice:**\n\n{selected['advice']}")
        if st.button("💬 Continue in Assistant", type="primary"):
            details = selected.get("pet_details") or "(the full pet details were not saved for this older assessment)"
            st.session_state.chat = [{"role": "assistant", "tools": [], "content": (
                f"Here is the saved assessment of **{title or selected['pet_summary']}** "
                f"({selected['pet_summary']}, saved {selected['created_at'][:10]}).\n\n"
                f"**Pet details:** {details}\n\n"
                f"**Prediction:** class {selected['adoption_speed']} ({selected['prediction_label']})\n\n"
                f"**Advice:**\n\n{selected['advice']}\n\n"
                "What has changed? For example: *\"We added 4 photos and a video. Predict again and save.\"*")}]
            st.session_state.selected = None
            st.session_state.main_tab = "💬 Assistant"
            st.rerun()

predict_tab, assistant_tab = st.tabs(["📋 Predict", "💬 Assistant"], key="main_tab", on_change="rerun")

# ------------------------------------------------------------------ Predict tab
with predict_tab:
    st.subheader("Predict adoption speed")
    st.write("Enter the pet's details as they appear in its adoption listing.")

    with st.form("predict_form"):
        col1, col2, col3 = st.columns(3)
        with col1:
            pet_type = st.selectbox("Type", list(PET_TYPES))
            name = st.text_input("Name (leave empty if none)")
            age = st.number_input("Age (months)", min_value=0, max_value=255, value=3)
            gender = st.selectbox("Gender", list(GENDERS))
            breed = st.selectbox("Breed", list(BREEDS))
            quantity = st.number_input("Number of pets in the listing", min_value=1, max_value=20, value=1)
        with col2:
            color1 = st.selectbox("Main colour", list(COLORS))
            color2 = st.selectbox("Second colour", ["None"] + list(COLORS))
            size = st.selectbox("Size when grown", list(SIZES), index=1)
            fur = st.selectbox("Fur length", list(FUR_LENGTHS))
            health_status = st.selectbox("Health", list(HEALTH))
            state = st.selectbox("State", list(STATES), index=list(STATES).index("Selangor"))
        with col3:
            vaccinated = st.selectbox("Vaccinated", list(YES_NO), index=2)
            dewormed = st.selectbox("Dewormed", list(YES_NO), index=2)
            sterilized = st.selectbox("Spayed / neutered", list(YES_NO), index=2)
            fee = st.number_input("Adoption fee (RM, 0 = free)", min_value=0.0, value=0.0, step=10.0)
            photos = st.number_input("Number of photos", min_value=0, max_value=30, value=1)
            videos = st.number_input("Number of videos", min_value=0, max_value=10, value=0)
        description = st.text_area("Description from the listing")
        submitted = st.form_submit_button("Predict", type="primary")

    if submitted:
        pet = {
            "Type": PET_TYPES[pet_type], "Name": name, "Age": int(age), "Breed1": BREEDS[breed], "Breed2": 0,
            "Gender": GENDERS[gender], "Color1": COLORS[color1], "Color2": COLORS.get(color2, 0), "Color3": 0,
            "MaturitySize": SIZES[size], "FurLength": FUR_LENGTHS[fur], "Vaccinated": YES_NO[vaccinated],
            "Dewormed": YES_NO[dewormed], "Sterilized": YES_NO[sterilized], "Health": HEALTH[health_status],
            "Quantity": int(quantity), "Fee": float(fee), "State": STATES[state],
            "VideoAmt": int(videos), "PhotoAmt": int(photos), "Description": description,
        }
        with st.spinner("Predicting..."):
            result = call_api("POST", "/predict", json=pet)
        if result:
            speed = result["adoption_speed"]
            st.metric("Predicted adoption speed", f"Class {speed}: {result['label']}")
            (st.warning if speed >= 3 else st.success)(SPEED_ADVICE[speed])
            table = pd.DataFrame({
                "Class": range(len(result["probabilities"])),
                "Meaning": list(result["probabilities"]),
                "Probability (%)": [round(p * 100, 1) for p in result["probabilities"].values()],
            })
            st.dataframe(
                table.style.apply(lambda row: ["background-color: rgba(255, 196, 0, 0.3)" if row["Class"] == speed
                                               else "" for _ in row], axis=1)
                           .format({"Probability (%)": "{:.1f}%"}),
                hide_index=True,
            )
            chart = table.assign(Outcome=[f"{c}: {m}" for c, m in zip(table["Class"], table["Meaning"])])
            st.bar_chart(chart, x="Outcome", y="Probability (%)", horizontal=True)

# ------------------------------------------------------------------ Assistant tab
with assistant_tab:
    st.subheader("FurCast Assistant")
    st.write("Describe a pet in your shelter and ask how fast it is likely to be adopted, ask about pet care, "
             "adoption rules or animal welfare, or ask the assistant to save the assessment to the shelter's records.")

    if "chat" not in st.session_state:
        st.session_state.chat = []      # list of {"role", "content", "tools"}
    if st.button("Start a new conversation"):
        st.session_state.chat = []

    for turn in st.session_state.chat:
        with st.chat_message(turn["role"]):
            st.markdown(turn["content"])
            if developer_view and turn.get("tools"):
                with st.expander("Tools used"):
                    for call in turn["tools"]:
                        st.write(f"**{call['tool']}**")
                        st.json(call["arguments"], expanded=False)

    message = st.chat_input("e.g. We have Luna, a 4-year-old female Persian cat, 1 photo, RM150 fee. "
                            "How can we help her get adopted sooner? Save this assessment.")
    if message:
        with st.chat_message("user"):
            st.markdown(message)
        history = [{"role": t["role"], "content": t["content"]} for t in st.session_state.chat]
        with st.chat_message("assistant"):
            with st.spinner("Thinking..."):
                result = call_api("POST", "/agent", json={"message": message, "history": history})
            if result:
                st.markdown(result["reply"])
                if developer_view and result["tools_used"]:
                    with st.expander("Tools used"):
                        for call in result["tools_used"]:
                            st.write(f"**{call['tool']}**")
                            st.json(call["arguments"], expanded=False)
        if result:
            st.session_state.chat.append({"role": "user", "content": message})
            st.session_state.chat.append({"role": "assistant", "content": result["reply"],
                                          "tools": result["tools_used"]})