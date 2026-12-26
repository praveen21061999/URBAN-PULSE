"""NYC complaints dashboard.   Run:  streamlit run app.py"""
import altair as alt
import mysql.connector
import pandas as pd
import streamlit as st

THRESHOLD_HOURS = 72
BLUE = "#257de0"
TILE_COLORS = {
    "total": "#1f66bd",    # blue
    "closure": "#007a14",  # green
    "open": "#b84a10",     # orange
    "median": "#6a4ce2",   # violet
    "over": "#c93435",     # red
}

st.set_page_config(page_title="NYC Complaints", page_icon="📊", layout="wide")


# ============================================================
# 1. Get the data from MySQL
# ============================================================
@st.cache_resource(ttl=600, show_spinner="Loading data from MySQL...")
def load_data():
    """Read the complaints table. The result is reused for 10 minutes."""
    conn = mysql.connector.connect(
        host="localhost",
        user="sa",
        port=3306,
        password="Denmark",
        database="nyc_data",
    )
    try:
        cursor = conn.cursor()
        sql = """
        select * from complaints
        """
        cursor.execute(sql)
        data = pd.DataFrame(cursor.fetchall(), columns=cursor.column_names)
    finally:
        conn.close()

    # Correct the column types
    for column in ["created_date", "closed_date"]:
        data[column] = pd.to_datetime(data[column])
    for column in ["latitude", "longitude"]:
        data[column] = data[column].astype(float)
    for column in ["agency", "complaint_type", "borough", "status"]:
        data[column] = data[column].fillna("Not recorded")

    # Extra columns used by the KPIs
    data["is_closed"] = data["status"].str.strip().str.lower() == "closed"
    hours = (data["closed_date"] - data["created_date"]).dt.total_seconds() / 3600
    data["hours"] = hours.where(hours >= 0)  # blank if a date is missing or closed before created
    return data


# ============================================================
# 2. Filters (shown on every page)
# ============================================================
def apply_filters(data):
    first = data["created_date"].min().date()
    last = data["created_date"].max().date()

    col1, col2, col3 = st.columns(3)
    dates = col1.date_input("Created date", (first, last), min_value=first, max_value=last)
    boroughs = col2.multiselect("Borough", sorted(data["borough"].unique()), placeholder="All boroughs")
    types = col3.multiselect("Complaint type", sorted(data["complaint_type"].unique()), placeholder="All complaint types")

    if len(dates) < 2:
        st.info("Choose an end date to see the results.")
        st.stop()

    start = pd.Timestamp(dates[0])
    end = pd.Timestamp(dates[1]) + pd.Timedelta(days=1)
    keep = (data["created_date"] >= start) & (data["created_date"] < end)
    if boroughs:
        keep &= data["borough"].isin(boroughs)
    if types:
        keep &= data["complaint_type"].isin(types)
    return data[keep]


# ============================================================
# 3. Charts and tables
# ============================================================
def kpi_tile(name, label, value, help_text):
    """Draw one KPI on a coloured card. The definition shows on the ? icon."""
    card = f".st-key-tile_{name}"
    st.html(
        f"<style>{card} {{background: {TILE_COLORS[name]}; border-radius: 12px; padding: 14px 10px;}}"
        f"{card} * {{color: white !important;}} {card} svg {{stroke: white !important;}}"
        f"{card} label p {{font-size: 13px;}}</style>"
    )
    with st.container(key=f"tile_{name}"):
        st.metric(label, value, help=help_text)


def bar_chart(data, value, title, number_format=",", sort=None):
    base = alt.Chart(data).encode(
        x=alt.X(f"{value}:Q", axis=None, scale=alt.Scale(domain=[0, max(float(data[value].max()) * 1.2, 1)])),
        y=alt.Y("name:N", title=None, sort=sort, axis=alt.Axis(labelLimit=200, ticks=False, domain=False)),
        tooltip=[alt.Tooltip("name:N", title="Name"), alt.Tooltip(f"{value}:Q", title=title, format=number_format)],
    )
    bars = base.mark_bar(color=BLUE, size=18, cornerRadiusEnd=4)
    labels = base.mark_text(align="left", dx=5, color="#7f7f7f").encode(text=alt.Text(f"{value}:Q", format=number_format))
    st.altair_chart((bars + labels).properties(height=30 * len(data) + 10), width="stretch")


def trend_chart(df):
    days = (df["created_date"].max() - df["created_date"].min()).days
    monthly = days > 180
    counts = df.resample("MS" if monthly else "D", on="created_date")["unique_key"].nunique()
    counts = counts.rename_axis("period").reset_index(name="requests")
    date_format = "%b %Y" if monthly else "%d %b %Y"

    st.subheader("Requests per month" if monthly else "Requests per day")
    chart = alt.Chart(counts).mark_line(color=BLUE, strokeWidth=2, point=alt.OverlayMarkDef(color=BLUE)).encode(
        x=alt.X("period:T", title=None, axis=alt.Axis(grid=False, format=date_format, tickCount=8, labelOverlap=True)),
        y=alt.Y("requests:Q", title=None, axis=alt.Axis(format=",d", tickCount=5)),
        tooltip=[
            alt.Tooltip("period:T", title="Period", format=date_format),
            alt.Tooltip("requests:Q", title="Requests", format=","),
        ],
    )
    st.altair_chart(chart, width="stretch")


def summarise(df, column):
    """Requests, closure rate and median hours for each value of a column."""
    summary = df.groupby(column).agg(
        requests=("unique_key", "nunique"),
        closure_rate=("is_closed", "mean"),
        median_hours=("hours", "median"),
    )
    return summary.sort_values("requests", ascending=False).rename_axis("name").reset_index()


def summary_table(summary, title):
    st.dataframe(
        summary,
        hide_index=True,
        width="stretch",
        column_config={
            "name": title,
            "requests": st.column_config.NumberColumn("Requests", format="localized"),
            "closure_rate": st.column_config.NumberColumn("Recorded closure", format="percent"),
            "median_hours": st.column_config.NumberColumn("Median resolution (hours)", format="%.1f"),
        },
    )


# ============================================================
# 4. Pages
# ============================================================
def overview_page():
    valid_hours = df["hours"].dropna()
    has_hours = len(valid_hours) > 0

    total = f"{df['unique_key'].nunique():,}"
    closure = f"{df['is_closed'].mean():.1%}"
    open_requests = f"{(~df['is_closed']).sum():,}"
    median = f"{valid_hours.median():,.1f} h" if has_hours else "N/A"
    over = f"{(valid_hours > THRESHOLD_HOURS).mean():.1%}" if has_hours else "N/A"

    k1, k2, k3, k4, k5 = st.columns(5)
    with k1:
        kpi_tile("total", "Total requests", total, "Distinct request identifiers in the filtered data.")
    with k2:
        kpi_tile("closure", "Recorded closure", closure,
                 "Share of filtered rows marked closed. This does not measure citizen satisfaction.")
    with k3:
        kpi_tile("open", "Open requests", open_requests, "Filtered rows not marked closed.")
    with k4:
        kpi_tile("median", "Median resolution", median, "Median valid resolution duration, in hours.")
    with k5:
        kpi_tile("over", f"Over {THRESHOLD_HOURS} hours", over,
                 f"Share of valid resolution durations longer than {THRESHOLD_HOURS} hours. "
                 "This is a project-defined cut-off, not an official service standard.")

    trend_chart(df)


def complaints_page():
    summary = summarise(df, "complaint_type")
    st.subheader("Top 10 complaint types")
    bar_chart(summary.head(10), "requests", "Requests")
    summary_table(summary, "Complaint type")


def boroughs_page():
    summary = summarise(df, "borough")
    st.subheader("Requests by borough")
    bar_chart(summary, "requests", "Requests")
    summary_table(summary, "Borough")

    points = df.dropna(subset=["latitude", "longitude"]).nlargest(5000, "created_date")
    if points.empty:
        st.info("No locations recorded.")
    else:
        st.subheader(f"Latest {len(points):,} locations")
        st.map(points[["latitude", "longitude"]], color=BLUE + "80", size=20)


def resolution_page():
    if df["hours"].notna().sum() == 0:
        st.info("No valid resolution durations for these filters.")
        return

    st.subheader("How long requests took to close")
    names = ["Up to 24 hours", "24 to 72 hours", "3 to 7 days", "Over 7 days"]
    groups = pd.cut(df["hours"], [0, 24, 72, 168, float("inf")], labels=names, include_lowest=True)
    counts = groups.value_counts(sort=False).rename_axis("name").reset_index(name="requests")
    bar_chart(counts.astype({"name": str}), "requests", "Requests", sort=names)

    st.subheader("Median resolution by agency (hours)")
    agencies = summarise(df, "agency").dropna(subset=["median_hours"])
    bar_chart(agencies.nlargest(15, "median_hours"), "median_hours", "Median hours", ",.1f")


def records_page():
    preview = df.nlargest(500, "created_date").drop(columns=["is_closed", "hours"])
    st.subheader(f"Latest {len(preview):,} of {len(df):,} records")
    st.dataframe(preview, hide_index=True, width="stretch",
                 column_config={"unique_key": st.column_config.NumberColumn(format="%d")})
    st.download_button("Download CSV", preview.to_csv(index=False), "complaints_preview.csv", "text/csv")


# ============================================================
# 5. Run the app
# ============================================================
page = st.navigation([
    st.Page(overview_page, title="Overview", icon="📊", default=True),
    st.Page(complaints_page, title="Complaint types", icon="📋"),
    st.Page(boroughs_page, title="Boroughs", icon="🗺️"),
    st.Page(resolution_page, title="Resolution time", icon="⏱️"),
    st.Page(records_page, title="Records", icon="🔎"),
])
st.title(page.title)

try:
    all_data = load_data()
except mysql.connector.Error as error:
    st.error("Could not get data from MySQL. Check that it is running and that the connection details are correct.")
    st.code(str(error))
    st.stop()

if all_data["created_date"].notna().sum() == 0:
    st.info("The complaints table has no records with a created date yet.")
    st.stop()

df = apply_filters(all_data)
if df.empty:
    st.info("No requests match these filters. Try a wider date range or remove a filter.")
    st.stop()

page.run()