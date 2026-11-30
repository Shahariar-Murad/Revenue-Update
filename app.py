import streamlit as st
import pandas as pd
from datetime import datetime, date, time, timedelta
import io

# Performance optimization
@st.cache_data
def load_csv_file(file_content, parse_dates_cols):
    """Cache CSV loading for better performance"""
    return pd.read_csv(io.BytesIO(file_content), parse_dates=parse_dates_cols)

@st.cache_data
def load_excel_file(file_content, parse_dates_cols):
    """Cache Excel loading for better performance"""
    return pd.read_excel(io.BytesIO(file_content), parse_dates=parse_dates_cols)

st.set_page_config(page_title="Payment Gateway Comparator", layout="wide")
st.title("Payment Gateway Revenue Comparator (GMT+3)")

# One global reporting period for every gateway and the combined summary.
today_gmt3 = (datetime.utcnow() + timedelta(hours=3)).date()
st.subheader("Global Reporting Period (GMT+3)")
filter_col1, filter_col2 = st.columns(2)
with filter_col1:
    global_start_date = st.date_input(
        "Start Date",
        value=today_gmt3,
        key="global_start_date",
    )
with filter_col2:
    global_end_date = st.date_input(
        "End Date",
        value=today_gmt3,
        key="global_end_date",
    )

if global_start_date > global_end_date:
    st.error("Start Date cannot be after End Date.")
    st.stop()

global_start_report = datetime.combine(global_start_date, time(0, 0, 0))
global_end_report = datetime.combine(global_end_date, time(23, 59, 59, 999999))
st.caption(
    f"Applied to all gateways and Summary: {global_start_date:%d %b %Y} to "
    f"{global_end_date:%d %b %Y} (GMT+3)"
)

# Create gateway tabs and a combined summary.
tab_zen, tab_bp, tab_coins, tab_confirmo, tab_binance, tab_payprocc, tab_bvnk, tab_summary = st.tabs(["ZEN", "BridgerPay", "Coins Buy", "Confirmo", "Binance Pay", "PayProcc", "BVNK", "Summary"])

# Futures classification shared by Order List plans and PSP descriptions
def is_futures_plan(plan_type):
    """Recognize Futures plans, FNL:003, and Direct 50000 USD labels."""
    if pd.isna(plan_type):
        return False
    normalized = " ".join(str(plan_type).lower().split())
    return (
        "futures" in normalized
        or "fnl:003" in normalized
        or "direct 50000 usd" in normalized
        or "fnf instant" in normalized  # Binance label for Direct 50000 USD
    )


def safe_set_column_widths(writer, sheet_name, df_out):
    """Safely auto-fit Excel columns without failing on mixed/Arrow-backed values."""
    ws = writer.sheets[sheet_name]
    for idx, col in enumerate(df_out.columns):
        try:
            values = df_out[col].tolist()
            max_value_len = max((len(str(v)) for v in values), default=0)
            max_len = min(max(max_value_len, len(str(col))) + 2, 80)
        except Exception:
            max_len = min(len(str(col)) + 2, 80)
        ws.set_column(idx, idx, max_len)


def display_summary_table(df):
    """Display summary with a clean column name for transaction count."""
    display_df = df.rename(columns={"Transaction_Count": "Transaction Count"})
    st.dataframe(display_df, use_container_width=True)


@st.cache_data
def load_shared_order_list(file_content, filename):
    """Load Order-list data and convert backend GMT+2 timestamps to GMT+3."""
    if filename.lower().endswith(".csv"):
        df = pd.read_csv(io.BytesIO(file_content), parse_dates=["Updated At", "Created At"])
    else:
        df = pd.read_excel(io.BytesIO(file_content), parse_dates=["Updated At", "Created At"])

    # The backend Order-list exports naive timestamps in GMT+2, while every
    # report in this app uses GMT+3. Convert before any filter or reconciliation.
    for column in ["Updated At", "Created At"]:
        if column not in df.columns:
            continue
        timestamps = pd.to_datetime(df[column], format="mixed", errors="coerce")
        if timestamps.dt.tz is not None:
            # An export with an explicit offset is converted directly, avoiding
            # a second manual one-hour shift.
            df[column] = timestamps.dt.tz_convert("Etc/GMT-3").dt.tz_localize(None)
        else:
            df[column] = timestamps + pd.Timedelta(hours=1)
    return df

def get_order_list_for_gateway(df_order_all, gateway_name, id_col="Transaction ID", remove_blank_id=True):
    """Filter the shared Order-list for a gateway, clean duplicates, and sort by Updated At."""
    required_cols = ["Gateway", "Updated At", "Plan Type", "Grand Total", id_col]
    missing_cols = [col for col in required_cols if col not in df_order_all.columns]
    if missing_cols:
        st.error(f"Combined Order-list is missing required column(s): {', '.join(missing_cols)}")
        st.stop()

    df_ord = df_order_all[
        df_order_all["Gateway"].astype(str).str.strip().eq(gateway_name)
    ].copy()

    # Direct 50000 USD is stored in Plan Name, while the reconciliation tabs
    # classify using Plan Type. Map only this plan so it is treated as Futures.
    if "Plan Name" in df_ord.columns:
        direct_50k_mask = (
            df_ord["Plan Name"].astype(str).str.strip().str.casefold()
            == "direct 50000 usd"
        )
        df_ord.loc[direct_50k_mask, "Plan Type"] = "Direct 50000 USD"

    if df_ord.empty:
        st.error(f"No Order-list rows found for Gateway='{gateway_name}' in the uploaded combined Order-list.")
        st.stop()

    if remove_blank_id:
        mask_blank_id = df_ord[id_col].isna() | (df_ord[id_col].astype(str).str.strip().isin(["", "None", "none", "nan", "NaN"]))
        if mask_blank_id.any():
            st.warning(f"Removed {mask_blank_id.sum()} blank/None {id_col} rows from {gateway_name} Order-list")
            df_ord = df_ord[~mask_blank_id].copy()

    duplicates = df_ord.duplicated(subset=[id_col], keep=False)
    if duplicates.any():
        st.warning(f"Removed {duplicates.sum()} duplicate {id_col} rows from {gateway_name} Order-list")
        df_ord = df_ord.drop_duplicates(subset=[id_col], keep="first")

    df_ord = df_ord.sort_values("Updated At")
    st.success(f"{gateway_name} Order-list rows selected from shared file: {len(df_ord)} clean entries")
    return df_ord

# Shared Order-list upload for gateway-to-order matching, including BVNK.
st.sidebar.header("Shared Order-list")
st.sidebar.caption("Reporting timezone: GMT+3 | Backend Order-list source: GMT+2 → GMT+3")
shared_order_file = st.sidebar.file_uploader(
    "Upload Combined Order-list File",
    key="shared_order_file",
    type=["csv", "xlsx"]
)

df_order_all = None
if shared_order_file:
    df_order_all = load_shared_order_list(shared_order_file.getvalue(), shared_order_file.name)
    st.sidebar.success(f"Loaded combined Order-list: {len(df_order_all)} rows")
    if "Gateway" in df_order_all.columns:
        st.sidebar.write("Gateway rows:")
        st.sidebar.dataframe(
            df_order_all["Gateway"].value_counts(dropna=False).rename_axis("Gateway").reset_index(name="Rows"),
            use_container_width=True
        )
else:
    st.sidebar.info("Upload one combined Order-list file here. Matching gateway tabs, including BVNK, will use it automatically.")

# --- ZEN Tab ---
with tab_zen:
    st.header("ZEN vs Order-list")
    zen_file = st.file_uploader("Upload ZEN Settlement File", key="zen_file", type=["csv", "xlsx"])

    if zen_file and df_order_all is not None:
        # Load ZEN with caching
        with st.spinner("Loading ZEN file..."):
            if zen_file.name.lower().endswith('.csv'):
                df_zen = load_csv_file(zen_file.read(), ["accepted_at"])
            else:
                df_zen = load_excel_file(zen_file.read(), ["accepted_at"])
            df_zen["accepted_at"] = df_zen["accepted_at"].dt.tz_localize(None)
            # ZEN timestamps are GMT+0; convert to reporting timezone GMT+3.
            df_zen["Report Datetime (GMT+3)"] = df_zen["accepted_at"] + pd.Timedelta(hours=3)

        # Validate gateway columns
        if not (df_zen.get("Gateway", pd.Series()).eq("Zen Pay").all()):
            st.error("ZEN file must have Gateway='Zen Pay'")
            st.stop()

        # Use the shared combined Order-list and filter only Zen Pay rows
        st.subheader("Step 2: Process ZEN Order List from Shared File")
        df_ord = get_order_list_for_gateway(df_order_all, "Zen Pay", id_col="Transaction ID")

        # Apply the global GMT+3 reporting period.
        df_zen_filt = df_zen[
            (df_zen["Report Datetime (GMT+3)"] >= global_start_report) &
            (df_zen["Report Datetime (GMT+3)"] <= global_end_report) &
            (df_zen["payment_channel"].str.lower() != "card") &
            (df_zen["transaction_type"].str.lower() == "purchase")
        ].copy()

        # Filter non-USD and duplicates
        mask_currency_zen = df_zen_filt["transaction_currency"].str.upper() != "USD"
        if mask_currency_zen.any():
            st.warning(f"Excluded {mask_currency_zen.sum()} non-USD transactions")
            df_zen_filt = df_zen_filt.loc[~mask_currency_zen]

        initial_zen_count = len(df_zen_filt)
        duplicates_zen = df_zen_filt.duplicated(subset=["merchant_transaction_id"], keep=False)
        if duplicates_zen.any():
            st.warning(f"Removed {duplicates_zen.sum()} duplicates from {initial_zen_count} ZEN transactions")
            df_zen_filt = df_zen_filt.drop_duplicates(subset=["merchant_transaction_id"], keep="first")
        st.info(f"ZEN PSP: {len(df_zen_filt)} clean transactions")

        # Clean Order List
        initial_ord_count = len(df_ord)
        duplicates_ord = df_ord.duplicated(subset=["Transaction ID"], keep=False)
        if duplicates_ord.any():
            st.warning(f"Removed {duplicates_ord.sum()} duplicates from Order List")
            df_ord = df_ord.drop_duplicates(subset=["Transaction ID"], keep="first")
        st.info(f"Order List: {len(df_ord)} clean entries")

        # Filter Order-list and select needed columns
        df_ord_filt = df_ord[
            (df_ord["Updated At"] >= global_start_report) &
            (df_ord["Updated At"] <= global_end_report)
        ][["Transaction ID", "Plan Type", "Grand Total"]].copy()

        # Merge on transaction ID
        df_merged = df_zen_filt.merge(
            df_ord_filt,
            left_on="merchant_transaction_id",
            right_on="Transaction ID",
            how="inner"
        )

        # Check amount mismatches
        mask_amt = df_merged["transaction_amount"] != df_merged["Grand Total"]
        if mask_amt.any():
            st.warning(f"Found {mask_amt.sum()} amount mismatches in ZEN:")
            st.dataframe(df_merged.loc[mask_amt, [
                "merchant_transaction_id", "transaction_amount", "Grand Total", "transaction_currency"
            ]])
        else:
            st.success("No amount mismatches")
        
        # Handle unmatched PSP entries (add to CFD)
        unmatched_zen_psp = df_zen_filt[~df_zen_filt["merchant_transaction_id"].isin(df_merged["merchant_transaction_id"])]
        if len(unmatched_zen_psp) > 0:
            st.warning(f"Found {len(unmatched_zen_psp)} unmatched ZEN PSP entries - adding to CFD:")
            st.dataframe(unmatched_zen_psp[["merchant_transaction_id", "accepted_at", "transaction_amount", "transaction_currency"]])
            # Add unmatched entries to CFD
            unmatched_zen_psp = unmatched_zen_psp.copy()
            unmatched_zen_psp["Plan Type"] = "CFD (Unmatched PSP)"
            unmatched_zen_psp["Grand Total"] = unmatched_zen_psp["transaction_amount"]
            df_merged = pd.concat([df_merged, unmatched_zen_psp], ignore_index=True)

        st.info(f"Final total: {len(df_merged)} transactions included in export")

        # Split into Futures vs CFD
        df_futures = df_merged[df_merged["Plan Type"].apply(is_futures_plan)].copy()
        df_cfd = df_merged[~df_merged["Plan Type"].apply(is_futures_plan)].copy()

        # Sort by datetime before export
        df_futures = df_futures.sort_values("accepted_at")
        df_cfd = df_cfd.sort_values("accepted_at")

        # Revenue summary in GMT+3
        df_futures["Date"] = df_futures["Report Datetime (GMT+3)"].dt.date
        df_cfd["Date"] = df_cfd["Report Datetime (GMT+3)"].dt.date
        df_futures["Category"] = "Futures"
        df_cfd["Category"] = "CFD"
        df_summary = pd.concat([
            df_cfd[["Date", "Category", "transaction_amount"]],
            df_futures[["Date", "Category", "transaction_amount"]]
        ])
        df_summary = df_summary.groupby(["Date", "Category"], as_index=False).agg(Revenue=("transaction_amount", "sum"), Transaction_Count=("transaction_amount", "count")).sort_values("Date")

        st.subheader("Datewise Revenue Summary (GMT+3)")
        display_summary_table(df_summary)

        # Excel output for ZEN
        output = io.BytesIO()
        with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
            cols = df_zen.columns.tolist()
            df_cfd[cols].to_excel(writer, sheet_name='CFD', index=False)
            df_futures[cols].to_excel(writer, sheet_name='Futures', index=False)
            df_summary.to_excel(writer, sheet_name='Revenue Summary', index=False)
            for sheet_name, df_out in [('CFD', df_cfd), ('Futures', df_futures), ('Revenue Summary', df_summary)]:
                safe_set_column_widths(writer, sheet_name, df_out)

        st.download_button(
            label="Download ZEN Comparison Report",
            data=output.getvalue(),
            file_name="zen_order_comparison.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        
        # Store in session state for Summary tab
        st.session_state['zen_summary'] = df_summary.copy()
        st.session_state['zen_summary']['Gateway'] = 'ZEN'
    else:
        st.info("Please upload the ZEN Settlement file and the shared combined Order-list file from the sidebar.")

# --- BridgerPay Tab ---
with tab_bp:
    st.header("BridgerPay vs Order-list")
    bp_file = st.file_uploader("Upload BridgerPay File", key="bp_file", type=["csv", "xlsx"])

    if bp_file and df_order_all is not None:
        # Load BridgerPay
        if bp_file.name.lower().endswith('.csv'):
            df_bp = pd.read_csv(bp_file)
        else:
            df_bp = pd.read_excel(bp_file)
        
        # Check if processing_date column exists and parse it
        if "processing_date" in df_bp.columns:
            # Use format=None to auto-detect the format, and utc=True for timezone-aware parsing
            df_bp["processing_date"] = pd.to_datetime(df_bp["processing_date"], format='mixed', utc=True)
            # Remove timezone info to keep as naive datetime
            df_bp["processing_date"] = df_bp["processing_date"].dt.tz_localize(None)
            # BridgerPay timestamps are GMT+0; convert to reporting timezone GMT+3.
            df_bp["Report Datetime (GMT+3)"] = df_bp["processing_date"] + pd.Timedelta(hours=3)
        else:
            st.error(f"BridgerPay file must contain 'processing_date' column. Found columns: {list(df_bp.columns)}")
            st.stop()

        # Validate and filter BridgerPay
        if not (df_bp.get("Gateway", pd.Series()).eq("Bridger Pay").all()):
            st.error("BridgerPay file must have Gateway='Bridger Pay'")
            st.stop()

        df_bp = df_bp[
            (df_bp.get("status", "").str.lower() == "approved") &
            (df_bp.get("type", "").str.lower() == "payment") &
            (df_bp.get("currency", "").str.upper() == "USD")
        ]

        # Remove duplicates
        initial_count = len(df_bp)
        duplicates_bp = df_bp.duplicated(subset=["merchantOrderId"], keep=False)
        if duplicates_bp.any():
            st.warning(f"Removed {duplicates_bp.sum()} duplicates from {initial_count} BridgerPay transactions")
            df_bp = df_bp.drop_duplicates(subset=["merchantOrderId"], keep="first")
        st.info(f"BridgerPay PSP: {len(df_bp)} clean transactions")

        # Apply the global GMT+3 reporting period.
        df_bp = df_bp[
            (df_bp['Report Datetime (GMT+3)'] >= global_start_report) &
            (df_bp['Report Datetime (GMT+3)'] <= global_end_report)
        ].copy()

        # Sort oldest→newest
        df_bp = df_bp.sort_values("processing_date")

        # Use the shared combined Order-list and filter only Bridger Pay rows
        st.subheader("Step 3: Process BridgerPay Order List from Shared File")
        df_ord2 = get_order_list_for_gateway(df_order_all, "Bridger Pay", id_col="Transaction ID")
        
        # Order-list timestamps were converted from backend GMT+2 to GMT+3 on load.
        df_ord2 = df_ord2[(df_ord2["Updated At"] >= global_start_report) & (df_ord2["Updated At"] <= global_end_report)].copy()

        # Merge and amount reconciliation for BP
        df_ord2_sel = df_ord2[["Transaction ID", "Plan Type", "Grand Total"]].copy()
        df_merged2 = df_bp.merge(
            df_ord2_sel,
            left_on="merchantOrderId",
            right_on="Transaction ID",
            how="inner"
        )
        mask_amt2 = df_merged2["amount"] != df_merged2["Grand Total"]
        if mask_amt2.any():
            st.warning(f"Found {mask_amt2.sum()} amount mismatches in BridgerPay:")
            st.dataframe(df_merged2.loc[mask_amt2, [
                "merchantOrderId", "amount", "Grand Total", "currency"
            ]])
        else:
            st.success("No amount mismatches")
        
        # Handle unmatched PSP entries (add to CFD)
        unmatched_bp_psp = df_bp[~df_bp["merchantOrderId"].isin(df_merged2["merchantOrderId"])]
        if len(unmatched_bp_psp) > 0:
            st.warning(f"Found {len(unmatched_bp_psp)} unmatched BridgerPay PSP entries - adding to CFD:")
            st.dataframe(unmatched_bp_psp[["merchantOrderId", "processing_date", "amount", "currency"]])
            # Add unmatched entries to CFD
            unmatched_bp_psp = unmatched_bp_psp.copy()
            unmatched_bp_psp["Plan Type"] = "CFD (Unmatched PSP)"
            unmatched_bp_psp["Grand Total"] = unmatched_bp_psp["amount"]
            df_merged2 = pd.concat([df_merged2, unmatched_bp_psp], ignore_index=True)

        st.info(f"Final total: {len(df_merged2)} transactions included in export")

        # Split into Futures vs CFD
        df_futures2 = df_merged2[df_merged2["Plan Type"].apply(is_futures_plan)].copy()
        df_cfd2 = df_merged2[~df_merged2["Plan Type"].apply(is_futures_plan)].copy()

        # Sort by datetime before export
        df_futures2 = df_futures2.sort_values("processing_date")
        df_cfd2 = df_cfd2.sort_values("processing_date")

        # Revenue summary in GMT+3
        df_futures2["Date"] = df_futures2["Report Datetime (GMT+3)"].dt.date
        df_cfd2["Date"] = df_cfd2["Report Datetime (GMT+3)"].dt.date
        df_futures2["Category"] = "Futures"
        df_cfd2["Category"] = "CFD"
        df_summary2 = pd.concat([
            df_cfd2[["Date", "Category", "amount"]],
            df_futures2[["Date", "Category", "amount"]]
        ])
        df_summary2 = df_summary2.groupby(["Date", "Category"], as_index=False).agg(Revenue=("amount", "sum"), Transaction_Count=("amount", "count")).sort_values("Date")

        st.subheader("Datewise Revenue Summary (GMT+3)")
        display_summary_table(df_summary2)

        # Excel output for BP
        output2 = io.BytesIO()
        with pd.ExcelWriter(output2, engine="xlsxwriter") as writer:
            cols_bp = df_bp.columns.tolist()
            df_cfd2[cols_bp].to_excel(writer, sheet_name='CFD', index=False)
            df_futures2[cols_bp].to_excel(writer, sheet_name='Futures', index=False)
            df_summary2.to_excel(writer, sheet_name='Revenue Summary', index=False)
            for sheet_name, df_out in [('CFD', df_cfd2), ('Futures', df_futures2), ('Revenue Summary', df_summary2)]:
                safe_set_column_widths(writer, sheet_name, df_out)

        st.download_button(
            label="Download BridgerPay Comparison Report",
            data=output2.getvalue(),
            file_name="bridgerpay_order_comparison.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        
        # Store in session state for Summary tab
        st.session_state['bp_summary'] = df_summary2.copy()
        st.session_state['bp_summary']['Gateway'] = 'BridgerPay'
    else:
        st.info("Please upload the BridgerPay file and the shared combined Order-list file from the sidebar.")

# --- Coins Buy Tab ---
with tab_coins:
    st.header("Coins Buy vs Order-list")
    coins_file = st.file_uploader("Upload Coins Buy File", key="coins_file", type=["csv", "xlsx"])

    if coins_file and df_order_all is not None:
        # Load Coins Buy
        if coins_file.name.lower().endswith('.csv'):
            df_coins = pd.read_csv(coins_file, parse_dates=["Created"])
        else:
            df_coins = pd.read_excel(coins_file, parse_dates=["Created"])
        df_coins["Created"] = df_coins["Created"].dt.tz_localize(None)
        # Coins Buy timestamps are GMT+0; convert to reporting timezone GMT+3.
        df_coins["Report Datetime (GMT+3)"] = df_coins["Created"] + pd.Timedelta(hours=3)

        # Calculate actual amount as Amount * Rate
        if "Amount" not in df_coins.columns or "Rate" not in df_coins.columns:
            st.error("Coins Buy file must contain 'Amount' and 'Rate' columns for calculation.")
            st.stop()
        df_coins["calculated_amount"] = df_coins["Amount"] * df_coins["Rate"]
        
        # Filter and check duplicates
        mask_high_amount = df_coins["calculated_amount"] > 2500
        if mask_high_amount.any():
            st.warning(f"Excluded {mask_high_amount.sum()} transactions > 2500:")
            excluded_transactions = df_coins[mask_high_amount][["Tracking ID", "Created", "Amount", "Rate", "calculated_amount"]]
            st.dataframe(excluded_transactions)
            df_coins = df_coins[~mask_high_amount].copy()

        duplicates_coins = df_coins.duplicated(subset=["Tracking ID"], keep=False)
        if duplicates_coins.any():
            st.info(f"Keeping {duplicates_coins.sum()} PSP duplicates for revenue:")
            duplicate_coins_data = df_coins[duplicates_coins].sort_values("Tracking ID")
            st.dataframe(duplicate_coins_data[["Tracking ID", "Created", "Amount", "Rate", "calculated_amount"]])
        st.info(f"Coins Buy PSP: {len(df_coins)} total transactions")

        # Apply the global GMT+3 reporting period.
        df_coins = df_coins[
            (df_coins['Report Datetime (GMT+3)'] >= global_start_report) &
            (df_coins['Report Datetime (GMT+3)'] <= global_end_report)
        ].copy()

        # Sort oldest→newest
        df_coins = df_coins.sort_values("Created")

        # Use the shared combined Order-list and filter only Crypto rows for Coins Buy
        st.subheader("Step 3: Process Coins Buy Order List from Shared File")
        if "Tracking ID" not in df_coins.columns:
            st.error("Coins Buy file must contain 'Tracking ID' column for matching.")
            st.stop()
        df_ord3 = get_order_list_for_gateway(df_order_all, "Crypto", id_col="Tracking ID")

        # Order-list timestamps were converted from backend GMT+2 to GMT+3 on load.
        df_ord3 = df_ord3[(df_ord3["Updated At"] >= global_start_report) & (df_ord3["Updated At"] <= global_end_report)].copy()

        # Handle blank Tracking ID and match
        mask_blank_tracking = df_coins["Tracking ID"].isna() | (df_coins["Tracking ID"].astype(str).str.strip() == "")
        df_blank_tracking = df_coins[mask_blank_tracking].copy()
        df_coins_with_tracking = df_coins[~mask_blank_tracking].copy()
        
        if len(df_blank_tracking) > 0:
            st.warning(f"Assigned {len(df_blank_tracking)} blank Tracking ID entries to CFD")
            df_blank_tracking["Plan Type"] = "CFD (Blank Tracking ID)"
            df_blank_tracking["Grand Total"] = df_blank_tracking["calculated_amount"]

        # Match with Order List
        df_ord3_sel = df_ord3[["Tracking ID", "Plan Type", "Grand Total"]].copy()
        df_merged3 = df_coins_with_tracking.merge(df_ord3_sel, on="Tracking ID", how="inner")
        
        if len(df_blank_tracking) > 0:
            df_merged3 = pd.concat([df_merged3, df_blank_tracking], ignore_index=True)
        
        initial_matched_count = len(df_merged3)
        st.success(f"Initial matches: {initial_matched_count - len(df_blank_tracking)} with Order List + {len(df_blank_tracking)} CFD (blank)")
        
        # Handle unmatched PSP entries (add to CFD)
        unmatched_coins_psp = df_coins_with_tracking[~df_coins_with_tracking["Tracking ID"].isin(df_ord3["Tracking ID"])]
        if len(unmatched_coins_psp) > 0:
            st.warning(f"Found {len(unmatched_coins_psp)} unmatched Coins Buy PSP entries - adding to CFD:")
            st.dataframe(unmatched_coins_psp[["Tracking ID", "Created", "calculated_amount"]])
            # Add unmatched entries to CFD
            unmatched_coins_psp = unmatched_coins_psp.copy()
            unmatched_coins_psp["Plan Type"] = "CFD (Unmatched PSP)"
            unmatched_coins_psp["Grand Total"] = unmatched_coins_psp["calculated_amount"]
            df_merged3 = pd.concat([df_merged3, unmatched_coins_psp], ignore_index=True)

        st.info(f"Final total: {len(df_merged3)} transactions included in export")

        # Sort all entries by Created datetime
        df_merged3 = df_merged3.sort_values("Created")

        # Amount reconciliation (no display needed for Coins Buy)

        # Split into Futures vs CFD
        df_futures3 = df_merged3[df_merged3["Plan Type"].apply(is_futures_plan)].copy()
        df_cfd3 = df_merged3[~df_merged3["Plan Type"].apply(is_futures_plan)].copy()

        # Revenue summary in GMT+3
        df_futures3["Date"] = df_futures3["Report Datetime (GMT+3)"].dt.date
        df_cfd3["Date"] = df_cfd3["Report Datetime (GMT+3)"].dt.date
        df_futures3["Category"] = "Futures"
        df_cfd3["Category"] = "CFD"
        df_summary3 = pd.concat([
            df_cfd3[["Date", "Category", "calculated_amount"]],
            df_futures3[["Date", "Category", "calculated_amount"]]
        ])
        df_summary3 = df_summary3.groupby(["Date", "Category"], as_index=False).agg(Revenue=("calculated_amount", "sum"), Transaction_Count=("calculated_amount", "count"))

        st.subheader("Datewise Revenue Summary (GMT+3)")
        display_summary_table(df_summary3)

        # Excel output for Coins Buy
        output3 = io.BytesIO()
        with pd.ExcelWriter(output3, engine="xlsxwriter") as writer:
            cols_coins = df_coins.columns.tolist()
            df_cfd3[cols_coins].to_excel(writer, sheet_name='CFD', index=False)
            df_futures3[cols_coins].to_excel(writer, sheet_name='Futures', index=False)
            df_summary3.to_excel(writer, sheet_name='Revenue Summary', index=False)
            for sheet_name, df_out in [('CFD', df_cfd3), ('Futures', df_futures3), ('Revenue Summary', df_summary3)]:
                safe_set_column_widths(writer, sheet_name, df_out)

        st.download_button(
            label="Download Coins Buy Comparison Report",
            data=output3.getvalue(),
            file_name="coinsbuy_order_comparison.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        
        # Store in session state for Summary tab
        st.session_state['coins_summary'] = df_summary3.copy()
        st.session_state['coins_summary']['Gateway'] = 'Coins Buy'
    else:
        st.info("Please upload the Coins Buy file and the shared combined Order-list file from the sidebar.")


# --- Confirmo Tab ---
with tab_confirmo:
    st.header("Confirmo vs Order-list")
    confirmo_file = st.file_uploader("Upload Confirmo File", key="confirmo_file", type=["csv", "xlsx"])

    if confirmo_file and df_order_all is not None:
        st.subheader("Step 1: Load Confirmo File")

        # Load Confirmo file and handle CSV files starting with sep=,
        if confirmo_file.name.lower().endswith('.csv'):
            raw_bytes = confirmo_file.read()
            raw_text = raw_bytes.decode("utf-8-sig", errors="replace")
            raw_lines = raw_text.splitlines()

            if raw_lines:
                first_line = raw_lines[0].strip().strip('"').strip("'").lower()
                if first_line == 'sep=,':
                    raw_text = "\n".join(raw_lines[1:])

            df_confirmo = pd.read_csv(io.StringIO(raw_text))
        else:
            df_confirmo = pd.read_excel(confirmo_file)

        required_confirmo_cols = ["CreatedAt", "ID", "Reference", "Status", "PaidAmount", "Customer-Settlement Rate"]
        missing_confirmo_cols = [col for col in required_confirmo_cols if col not in df_confirmo.columns]
        if missing_confirmo_cols:
            st.error(f"Confirmo file must contain these columns: {', '.join(missing_confirmo_cols)}. Found columns: {list(df_confirmo.columns)}")
            st.stop()

        # Parse datetime and numeric columns
        df_confirmo["CreatedAt"] = pd.to_datetime(df_confirmo["CreatedAt"], format="%d.%m.%Y %H:%M:%S", errors="coerce")
        # Confirmo timestamps are GMT+0; convert to reporting timezone GMT+3.
        df_confirmo["Report Datetime (GMT+3)"] = df_confirmo["CreatedAt"] + pd.Timedelta(hours=3)
        numeric_cols_confirmo = ["PaidAmount", "Customer-Settlement Rate", "Credited", "MerchantAmount", "CustomerAmount"]
        for col in numeric_cols_confirmo:
            if col in df_confirmo.columns:
                df_confirmo[col] = pd.to_numeric(df_confirmo[col], errors="coerce")

        # Revenue logic: PaidAmount * Customer-Settlement Rate
        df_confirmo["Calculated Revenue"] = df_confirmo["PaidAmount"] * df_confirmo["Customer-Settlement Rate"]

        # Keep only paid rows
        initial_confirmo_count = len(df_confirmo)
        df_confirmo = df_confirmo[df_confirmo["Status"].astype(str).str.upper() == "PAID"].copy()
        st.info(f"Filtered {initial_confirmo_count} → {len(df_confirmo)} transactions (Status=PAID)")

        # Remove rows with invalid CreatedAt
        invalid_created = df_confirmo["CreatedAt"].isna()
        if invalid_created.any():
            st.warning(f"Removed {invalid_created.sum()} rows with invalid CreatedAt")
            df_confirmo = df_confirmo[~invalid_created].copy()

        # Remove duplicates by ID
        duplicates_confirmo = df_confirmo.duplicated(subset=["ID"], keep=False)
        if duplicates_confirmo.any():
            st.warning(f"Removed {duplicates_confirmo.sum()} duplicates from Confirmo transactions")
            df_confirmo = df_confirmo.drop_duplicates(subset=["ID"], keep="first")
        st.info(f"Confirmo PSP: {len(df_confirmo)} clean transactions")

        # Apply the global GMT+3 reporting period.
        df_confirmo = df_confirmo[
            (df_confirmo["Report Datetime (GMT+3)"] >= global_start_report) &
            (df_confirmo["Report Datetime (GMT+3)"] <= global_end_report)
        ].copy()

        # Sort oldest→newest
        df_confirmo = df_confirmo.sort_values("CreatedAt")

        # Use the shared combined Order-list and filter only Confirmo rows
        st.subheader("Step 2: Process Confirmo Order List from Shared File")
        df_ord_conf = get_order_list_for_gateway(df_order_all, "Confirmo", id_col="Transaction ID")

        # Order-list timestamps were converted from backend GMT+2 to GMT+3 on load.
        df_ord_conf = df_ord_conf[(df_ord_conf["Updated At"] >= global_start_report) & (df_ord_conf["Updated At"] <= global_end_report)].copy()

        # Match Confirmo ID with Transaction ID using previous logic
        df_ord_conf_sel = df_ord_conf[["Transaction ID", "Plan Type", "Grand Total"]].copy()
        df_merged_conf = df_confirmo.merge(
            df_ord_conf_sel,
            left_on="ID",
            right_on="Transaction ID",
            how="inner"
        )

        # Show comparison against order-list grand total using Calculated Revenue
        mask_amt_conf = df_merged_conf["Calculated Revenue"].round(6) != pd.to_numeric(df_merged_conf["Grand Total"], errors="coerce").round(6)
        if mask_amt_conf.any():
            st.warning(f"Found {mask_amt_conf.sum()} amount mismatches in Confirmo:")
            display_cols = ["ID", "PaidAmount", "Customer-Settlement Rate", "Calculated Revenue", "Grand Total"]
            existing_display_cols = [col for col in display_cols if col in df_merged_conf.columns]
            st.dataframe(df_merged_conf.loc[mask_amt_conf, existing_display_cols])
        else:
            st.success("No amount mismatches")

        # Handle unmatched PSP entries (add to CFD)
        unmatched_confirmo_psp = df_confirmo[~df_confirmo["ID"].isin(df_merged_conf["ID"])]
        if len(unmatched_confirmo_psp) > 0:
            st.warning(f"Found {len(unmatched_confirmo_psp)} unmatched Confirmo PSP entries - adding to CFD:")
            display_unmatched_cols = [col for col in ["ID", "Reference", "CreatedAt", "PaidAmount", "Customer-Settlement Rate", "Calculated Revenue"] if col in unmatched_confirmo_psp.columns]
            st.dataframe(unmatched_confirmo_psp[display_unmatched_cols])
            unmatched_confirmo_psp = unmatched_confirmo_psp.copy()
            unmatched_confirmo_psp["Plan Type"] = "CFD (Unmatched PSP)"
            unmatched_confirmo_psp["Grand Total"] = unmatched_confirmo_psp["Calculated Revenue"]
            df_merged_conf = pd.concat([df_merged_conf, unmatched_confirmo_psp], ignore_index=True)

        st.info(f"Final total: {len(df_merged_conf)} transactions included in export")

        # Split into Futures vs CFD
        df_futures_conf = df_merged_conf[df_merged_conf["Plan Type"].apply(is_futures_plan)].copy()
        df_cfd_conf = df_merged_conf[~df_merged_conf["Plan Type"].apply(is_futures_plan)].copy()

        # Sort by datetime before export
        df_futures_conf = df_futures_conf.sort_values("CreatedAt")
        df_cfd_conf = df_cfd_conf.sort_values("CreatedAt")

        # Revenue summary in GMT+3
        df_futures_conf["Date"] = df_futures_conf["Report Datetime (GMT+3)"].dt.date
        df_cfd_conf["Date"] = df_cfd_conf["Report Datetime (GMT+3)"].dt.date
        df_futures_conf["Category"] = "Futures"
        df_cfd_conf["Category"] = "CFD"

        df_summary_conf = pd.concat([
            df_cfd_conf[["Date", "Category", "Calculated Revenue"]],
            df_futures_conf[["Date", "Category", "Calculated Revenue"]]
        ])
        df_summary_conf = df_summary_conf.groupby(["Date", "Category"], as_index=False).agg(Revenue=("Calculated Revenue", "sum"), Transaction_Count=("Calculated Revenue", "count")).sort_values("Date")

        st.subheader("Datewise Revenue Summary (GMT+3)")
        display_summary_table(df_summary_conf)

        # Excel output for Confirmo
        output_conf = io.BytesIO()
        with pd.ExcelWriter(output_conf, engine="xlsxwriter") as writer:
            cols_conf = df_confirmo.columns.tolist()
            if "Calculated Revenue" not in cols_conf:
                cols_conf.append("Calculated Revenue")
            df_cfd_conf[cols_conf].to_excel(writer, sheet_name='CFD', index=False)
            df_futures_conf[cols_conf].to_excel(writer, sheet_name='Futures', index=False)
            df_summary_conf.to_excel(writer, sheet_name='Revenue Summary', index=False)

            for sheet_name, df_out in [('CFD', df_cfd_conf[cols_conf]), ('Futures', df_futures_conf[cols_conf]), ('Revenue Summary', df_summary_conf)]:
                safe_set_column_widths(writer, sheet_name, df_out)

        st.download_button(
            label="Download Confirmo Comparison Report",
            data=output_conf.getvalue(),
            file_name="confirmo_order_comparison.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )

        # Store in session state for Summary tab
        st.session_state['confirmo_summary'] = df_summary_conf.copy()
        st.session_state['confirmo_summary']['Gateway'] = 'Confirmo'
    else:
        st.info("Please upload the Confirmo file and the shared combined Order-list file from the sidebar.")



# --- Binance Pay Tab ---
with tab_binance:
    st.header("Binance Pay Revenue Report")
    st.caption("Binance source timezone: GMT+0 (UTC) → reporting timezone: GMT+3")
    binance_file = st.file_uploader(
        "Upload Binance Paid Transactions File",
        key="binance_file",
        type=["xls", "xlsx", "csv"]
    )

    if binance_file:
        st.subheader("Step 1: Load Binance File")

        # Binance exports can have an .xls filename while containing an XLSX workbook.
        # Read Excel uploads from bytes with openpyxl so both .xls-named and .xlsx files work.
        if binance_file.name.lower().endswith(".csv"):
            df_binance = pd.read_csv(binance_file)
        else:
            df_binance = pd.read_excel(io.BytesIO(binance_file.getvalue()), engine="openpyxl")

        required_binance_cols = [
            "TransactionId",
            "Product Description",
            "Merchant Reference",
            "Transaction Currency",
            "Transaction Amount",
            "Transaction date",
            "Transaction status",
        ]
        missing_binance_cols = [col for col in required_binance_cols if col not in df_binance.columns]
        if missing_binance_cols:
            st.error(
                "Binance file must contain these columns: "
                + ", ".join(missing_binance_cols)
                + f". Found columns: {list(df_binance.columns)}"
            )
            st.stop()

        # Binance transaction date is GMT+0 / UTC.
        df_binance["Transaction date"] = pd.to_datetime(
            df_binance["Transaction date"],
            errors="coerce",
            utc=True
        ).dt.tz_localize(None)
        df_binance["Report Datetime (GMT+3)"] = df_binance["Transaction date"] + pd.Timedelta(hours=3)
        df_binance["Transaction Amount"] = pd.to_numeric(df_binance["Transaction Amount"], errors="coerce")

        invalid_binance_date = df_binance["Transaction date"].isna()
        if invalid_binance_date.any():
            st.warning(f"Removed {invalid_binance_date.sum()} rows with invalid Transaction date")
            df_binance = df_binance[~invalid_binance_date].copy()

        invalid_binance_amount = df_binance["Transaction Amount"].isna()
        if invalid_binance_amount.any():
            st.warning(f"Removed {invalid_binance_amount.sum()} rows with invalid Transaction Amount")
            df_binance = df_binance[~invalid_binance_amount].copy()

        # Keep only successfully paid transactions.
        initial_binance_count = len(df_binance)
        df_binance = df_binance[
            df_binance["Transaction status"].astype(str).str.strip().str.upper().eq("PAID")
        ].copy()
        st.info(f"Filtered {initial_binance_count} → {len(df_binance)} transactions (Transaction status=PAID)")

        # Remove duplicates by Binance TransactionId.
        st.subheader("Step 2: Remove Duplicates")
        duplicates_binance = df_binance.duplicated(subset=["TransactionId"], keep=False)
        if duplicates_binance.any():
            st.warning(f"Found {duplicates_binance.sum()} duplicate Binance transactions (removed)")
            df_binance = df_binance.drop_duplicates(subset=["TransactionId"], keep="first")
        st.info(f"Binance Pay: {len(df_binance)} clean transactions after duplicate removal")

        if df_binance.empty:
            st.warning("No PAID Binance transactions found after filtering.")
            st.stop()

        # Apply the global GMT+3 reporting period.
        df_binance = df_binance[
            (df_binance["Report Datetime (GMT+3)"] >= global_start_report) &
            (df_binance["Report Datetime (GMT+3)"] <= global_end_report)
        ].copy()
        st.info(f"Filtered to {len(df_binance)} Binance transactions in the global GMT+3 period")

        # Split CFD / Futures using Binance Product Description, same direct-file classification approach as PayProcc.
        st.subheader("Step 3: Split by Category")
        df_binance["is_futures"] = df_binance["Product Description"].apply(
            is_futures_plan
        )
        df_futures_binance = df_binance[df_binance["is_futures"]].copy()
        df_cfd_binance = df_binance[~df_binance["is_futures"]].copy()
        st.info(
            f"Futures: {len(df_futures_binance)} transactions | "
            f"CFD: {len(df_cfd_binance)} transactions"
        )

        # Sort by the reporting timestamp.
        df_futures_binance = df_futures_binance.sort_values("Report Datetime (GMT+3)")
        df_cfd_binance = df_cfd_binance.sort_values("Report Datetime (GMT+3)")

        # Revenue summary in GMT+3.
        st.subheader("Step 4: Revenue Summary (GMT+3)")
        df_futures_binance["Date"] = df_futures_binance["Report Datetime (GMT+3)"].dt.date
        df_cfd_binance["Date"] = df_cfd_binance["Report Datetime (GMT+3)"].dt.date
        df_futures_binance["Category"] = "Futures"
        df_cfd_binance["Category"] = "CFD"

        df_summary_binance = pd.concat([
            df_cfd_binance[["Date", "Category", "Transaction Amount"]],
            df_futures_binance[["Date", "Category", "Transaction Amount"]]
        ])
        df_summary_binance = df_summary_binance.groupby(
            ["Date", "Category"], as_index=False
        ).agg(
            Revenue=("Transaction Amount", "sum"),
            Transaction_Count=("Transaction Amount", "count")
        ).sort_values(["Date", "Category"])

        st.subheader("Datewise Revenue Summary")
        display_summary_table(df_summary_binance)

        # Excel output for Binance Pay.
        st.subheader("Step 5: Download Report")
        output_binance = io.BytesIO()
        with pd.ExcelWriter(output_binance, engine="xlsxwriter") as writer:
            df_cfd_binance.to_excel(writer, sheet_name="CFD", index=False)
            df_futures_binance.to_excel(writer, sheet_name="Futures", index=False)
            df_summary_binance.to_excel(writer, sheet_name="Revenue Summary", index=False)
            for sheet_name, df_out in [
                ("CFD", df_cfd_binance),
                ("Futures", df_futures_binance),
                ("Revenue Summary", df_summary_binance),
            ]:
                safe_set_column_widths(writer, sheet_name, df_out)

        st.download_button(
            label="Download Binance Pay Revenue Report",
            data=output_binance.getvalue(),
            file_name="binance_pay_revenue_report_gmt3.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )

        # Store in session state for Summary tab.
        st.session_state["binance_summary"] = df_summary_binance.copy()
        st.session_state["binance_summary"]["Gateway"] = "Binance Pay"
    else:
        st.info("Please upload the Binance paid transactions file to generate the GMT+3 revenue report.")


# --- PayProcc Tab ---
with tab_payprocc:
    st.header("PayProcc Revenue Report")
    payprocc_file = st.file_uploader("Upload PayProcc File", key="payprocc_file", type=["csv", "xlsx", "txt"])

    if payprocc_file:
        # Load PayProcc file (simple like other tabs)
        st.subheader("Step 1: Load PayProcc File")
        if payprocc_file.name.lower().endswith('.csv') or payprocc_file.name.lower().endswith('.txt'):
            df_payprocc = pd.read_csv(payprocc_file)
        else:
            df_payprocc = pd.read_excel(payprocc_file)
        
        # Parse Transaction Date
        if "Transaction Date" in df_payprocc.columns:
            df_payprocc["Transaction Date"] = pd.to_datetime(df_payprocc["Transaction Date"])
            # PayProcc uploads are expected to already be in GMT+3. No timezone conversion is applied.
            df_payprocc["Report Datetime (GMT+3)"] = df_payprocc["Transaction Date"]
        else:
            st.error(f"PayProcc file must contain 'Transaction Date' column. Found columns: {list(df_payprocc.columns)}")
            st.stop()
        
        st.success(f"Loaded {len(df_payprocc)} PayProcc transactions")
        
        # Validate required columns
        required_cols = ["Payment Public ID", "Amount", "Exchange Rate", "Description", "Type", "Status"]
        missing_cols = [col for col in required_cols if col not in df_payprocc.columns]
        if missing_cols:
            st.error(f"PayProcc file must contain these columns: {', '.join(missing_cols)}. Found columns: {list(df_payprocc.columns)}")
            st.stop()
        
        # Filter for Type = "sale" and Status = "success"
        initial_count_pp = len(df_payprocc)
        df_payprocc = df_payprocc[
            (df_payprocc["Type"].str.lower() == "sale") & 
            (df_payprocc["Status"].str.lower() == "success")
        ].copy()
        st.info(f"Filtered {initial_count_pp} → {len(df_payprocc)} transactions (Type=sale, Status=success)")
        
        # Remove duplicates by Payment Public ID
        st.subheader("Step 2: Remove Duplicates")
        initial_count_pp = len(df_payprocc)
        duplicates_pp = df_payprocc.duplicated(subset=["Payment Public ID"], keep=False)
        if duplicates_pp.any():
            st.warning(f"Found {duplicates_pp.sum()} duplicate transactions (removed)")
            df_payprocc = df_payprocc.drop_duplicates(subset=["Payment Public ID"], keep="first")
        st.info(f"PayProcc: {len(df_payprocc)} clean transactions after duplicate removal")
        
        # Apply the global GMT+3 reporting period. PayProcc input is already GMT+3.
        df_payprocc = df_payprocc[
            (df_payprocc['Report Datetime (GMT+3)'] >= global_start_report) &
            (df_payprocc['Report Datetime (GMT+3)'] <= global_end_report)
        ].copy()
        st.info(f"Filtered to {len(df_payprocc)} transactions in the global GMT+3 period")
        
        # Calculate final amount
        st.subheader("Step 3: Calculate Final Amount")
        # If Exchange Rate is empty, use Amount directly (already in USD)
        # If Exchange Rate has value, calculate Amount / Exchange Rate
        df_payprocc["Final Amount"] = df_payprocc.apply(
            lambda row: row["Amount"] if pd.isna(row["Exchange Rate"]) or row["Exchange Rate"] == 0 
            else row["Amount"] / row["Exchange Rate"], 
            axis=1
        )
        st.success(f"Calculated Final Amount (USD conversion applied)")
        
        # Split into Futures and CFD based on Description
        st.subheader("Step 4: Split by Category")
        
        # Check if Description contains "futures" (case-insensitive)
        df_payprocc["is_futures"] = df_payprocc["Description"].apply(
            is_futures_plan
        )
        
        df_futures_pp = df_payprocc[df_payprocc["is_futures"]].copy()
        df_cfd_pp = df_payprocc[~df_payprocc["is_futures"]].copy()
        
        st.info(f"Futures: {len(df_futures_pp)} transactions | CFD: {len(df_cfd_pp)} transactions")
        
        # Sort by Transaction Date (ascending order)
        df_futures_pp = df_futures_pp.sort_values("Transaction Date")
        df_cfd_pp = df_cfd_pp.sort_values("Transaction Date")
        
        # Revenue summary in GMT+3
        st.subheader("Step 5: Revenue Summary (GMT+3)")
        df_futures_pp["Date"] = df_futures_pp["Report Datetime (GMT+3)"].dt.date
        df_cfd_pp["Date"] = df_cfd_pp["Report Datetime (GMT+3)"].dt.date
        df_futures_pp["Category"] = "Futures"
        df_cfd_pp["Category"] = "CFD"
        
        df_summary_pp = pd.concat([
            df_cfd_pp[["Date", "Category", "Final Amount"]],
            df_futures_pp[["Date", "Category", "Final Amount"]]
        ])
        df_summary_pp = df_summary_pp.groupby(["Date", "Category"], as_index=False).agg(Revenue=("Final Amount", "sum"), Transaction_Count=("Final Amount", "count"))
        
        st.subheader("Datewise Revenue Summary")
        display_summary_table(df_summary_pp)
        
        # Excel output for PayProcc
        st.subheader("Step 6: Download Report")
        output_pp = io.BytesIO()
        with pd.ExcelWriter(output_pp, engine="xlsxwriter") as writer:
            # Write sheets
            df_cfd_pp.to_excel(writer, sheet_name='CFD', index=False)
            df_futures_pp.to_excel(writer, sheet_name='Futures', index=False)
            df_summary_pp.to_excel(writer, sheet_name='Revenue Summary', index=False)
            
            # Auto-adjust column widths
            for sheet_name, df_out in [('CFD', df_cfd_pp), ('Futures', df_futures_pp), ('Revenue Summary', df_summary_pp)]:
                safe_set_column_widths(writer, sheet_name, df_out)

        st.download_button(
            label="Download PayProcc Revenue Report",
            data=output_pp.getvalue(),
            file_name="payprocc_revenue_report.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        
        # Store in session state for Summary tab
        st.session_state['payprocc_summary'] = df_summary_pp.copy()
        st.session_state['payprocc_summary']['Gateway'] = 'PayProcc'
    else:
        st.info("Please upload the PayProcc file to generate revenue report.")

# --- BVNK Tab ---
with tab_bvnk:
    st.header("BVNK Revenue Report")
    st.caption(
        "BVNK source timezone: GMT+0 (UTC) → reporting timezone: GMT+3. "
        "Fees are excluded; only paymentIn, overPayment, and underPayment are included."
    )
    bvnk_file = st.file_uploader(
        "Upload BVNK Transaction Report",
        key="bvnk_file",
        type=["csv", "xlsx"],
    )

    if bvnk_file and df_order_all is not None:
        if bvnk_file.name.lower().endswith(".csv"):
            df_bvnk = pd.read_csv(bvnk_file)
        else:
            df_bvnk = pd.read_excel(bvnk_file)

        required_bvnk_cols = [
            "Date Created", "Transaction ID", "Merchant Reference",
            "Transaction Context", "Amount", "Payment Status",
        ]
        missing_bvnk_cols = [col for col in required_bvnk_cols if col not in df_bvnk.columns]
        if missing_bvnk_cols:
            st.error(
                "BVNK file must contain these columns: "
                + ", ".join(missing_bvnk_cols)
                + f". Found columns: {list(df_bvnk.columns)}"
            )
            st.stop()

        # BVNK's Date Created field is UTC/GMT+0.
        df_bvnk["Date Created"] = pd.to_datetime(df_bvnk["Date Created"], errors="coerce")
        df_bvnk["Report Datetime (GMT+3)"] = df_bvnk["Date Created"] + pd.Timedelta(hours=3)
        df_bvnk["Amount"] = pd.to_numeric(df_bvnk["Amount"], errors="coerce")

        # Fees do not contribute to revenue, but the downloadable CFD/Futures
        # details show the related completed processing fee for each payment.
        # Keep the signed source amount so it reconciles to the BVNK ledger.
        df_bvnk_processing_fees = (
            df_bvnk[
                df_bvnk["Payment Status"].astype(str).str.strip().str.upper().eq("COMPLETE")
                & df_bvnk["Transaction Context"].eq("processingFee")
            ]
            .groupby("Merchant Reference", as_index=False)["Amount"]
            .sum()
            .rename(columns={"Amount": "Processing Fee"})
        )

        invalid_bvnk = df_bvnk["Report Datetime (GMT+3)"].isna() | df_bvnk["Amount"].isna()
        if invalid_bvnk.any():
            st.warning(f"Removed {invalid_bvnk.sum()} BVNK rows with invalid date or amount")
            df_bvnk = df_bvnk[~invalid_bvnk].copy()

        # Only completed incoming payment components are revenue. This deliberately
        # excludes processing/payment fees and all other BVNK transaction contexts.
        initial_bvnk_count = len(df_bvnk)
        df_bvnk = df_bvnk[
            df_bvnk["Payment Status"].astype(str).str.strip().str.upper().eq("COMPLETE")
            & df_bvnk["Transaction Context"].isin(["paymentIn", "overPayment", "underPayment"])
            & df_bvnk["Amount"].gt(0)
        ].copy()
        if "Description" in df_bvnk.columns:
            fee_mask = df_bvnk["Description"].astype(str).str.contains("fee", case=False, na=False)
            df_bvnk = df_bvnk[~fee_mask].copy()
        st.info(
            f"Filtered {initial_bvnk_count} → {len(df_bvnk)} completed BVNK revenue rows "
            "(paymentIn, overPayment, underPayment; fees excluded)"
        )

        duplicate_bvnk = df_bvnk.duplicated(subset=["Transaction ID"], keep=False)
        if duplicate_bvnk.any():
            st.warning(f"Removed {duplicate_bvnk.sum()} duplicate BVNK Transaction ID rows")
            df_bvnk = df_bvnk.drop_duplicates(subset=["Transaction ID"], keep="first")

        df_bvnk = df_bvnk[
            (df_bvnk["Report Datetime (GMT+3)"] >= global_start_report)
            & (df_bvnk["Report Datetime (GMT+3)"] <= global_end_report)
        ].copy()
        st.info(f"Filtered to {len(df_bvnk)} BVNK rows in the global GMT+3 period")

        st.subheader("Step 2: Match BVNK to Order-list")
        # BVNK Merchant Reference is the BVP identifier stored in backend Tracking ID.
        df_ord_bvnk = get_order_list_for_gateway(
            df_order_all, "BVNK PayIn", id_col="Tracking ID"
        )
        order_lookup_cols = ["Tracking ID", "Plan Type", "Plan Name", "Grand Total"]
        df_bvnk = df_bvnk.merge(
            df_ord_bvnk[order_lookup_cols],
            how="left",
            left_on="Merchant Reference",
            right_on="Tracking ID",
        )
        df_bvnk = df_bvnk.merge(
            df_bvnk_processing_fees,
            how="left",
            on="Merchant Reference",
        )
        df_bvnk["Processing Fee"] = df_bvnk["Processing Fee"].fillna(0)

        # paymentIn and overPayment inherit the product category from Order-list.
        # An underPayment has no corresponding backend order, so it is classified as
        # CFD using the same approach as unmatched PSP transactions in other tabs.
        matched_context = df_bvnk["Transaction Context"].isin(["paymentIn", "overPayment"])
        matched_order = df_bvnk["Tracking ID"].notna()
        df_bvnk["Category Source"] = "Order-list match"
        df_bvnk.loc[~matched_order & matched_context, "Category Source"] = "CFD (Unmatched BVNK)"
        df_bvnk.loc[df_bvnk["Transaction Context"].eq("underPayment"), "Category Source"] = "CFD (Underpayment)"
        df_bvnk["Category"] = "CFD"
        futures_mask = matched_context & matched_order & df_bvnk["Plan Type"].apply(is_futures_plan)
        df_bvnk.loc[futures_mask, "Category"] = "Futures"

        payment_in_overpayment = df_bvnk["Transaction Context"].isin(["paymentIn", "overPayment"])
        matched_count = int((payment_in_overpayment & matched_order).sum())
        unmatched_count = int((payment_in_overpayment & ~matched_order).sum())
        underpayment_count = int(df_bvnk["Transaction Context"].eq("underPayment").sum())
        st.info(
            f"Order-list matched paymentIn/overPayment rows: {matched_count} | "
            f"Unmatched paymentIn/overPayment rows treated as CFD: {unmatched_count} | "
            f"Underpayments treated as CFD: {underpayment_count}"
        )

        st.subheader("Step 3: Revenue Summary (GMT+3)")
        df_bvnk["Date"] = df_bvnk["Report Datetime (GMT+3)"].dt.date
        df_summary_bvnk = df_bvnk.groupby(["Date", "Category"], as_index=False).agg(
            Revenue=("Amount", "sum"),
            # BVNK can represent one merchant payment with separate paymentIn and
            # overPayment ledger rows. Count the merchant payment once.
            Transaction_Count=("Merchant Reference", "nunique"),
        ).sort_values(["Date", "Category"])
        display_summary_table(df_summary_bvnk)

        st.subheader("BVNK Included Components")
        df_bvnk_components = df_bvnk.groupby("Transaction Context", as_index=False).agg(
            Revenue=("Amount", "sum"),
            Transaction_Count=("Merchant Reference", "nunique"),
        ).sort_values("Transaction Context")
        display_summary_table(df_bvnk_components)

        st.subheader("Step 4: Download Report")
        df_bvnk_cfd = df_bvnk[df_bvnk["Category"].eq("CFD")].sort_values("Report Datetime (GMT+3)")
        df_bvnk_futures = df_bvnk[df_bvnk["Category"].eq("Futures")].sort_values("Report Datetime (GMT+3)")
        output_bvnk = io.BytesIO()
        with pd.ExcelWriter(output_bvnk, engine="xlsxwriter") as writer:
            df_bvnk_cfd.to_excel(writer, sheet_name="CFD", index=False)
            df_bvnk_futures.to_excel(writer, sheet_name="Futures", index=False)
            df_summary_bvnk.to_excel(writer, sheet_name="Revenue Summary", index=False)
            df_bvnk_components.to_excel(writer, sheet_name="Included Components", index=False)
            for sheet_name, df_out in [
                ("CFD", df_bvnk_cfd),
                ("Futures", df_bvnk_futures),
                ("Revenue Summary", df_summary_bvnk),
                ("Included Components", df_bvnk_components),
            ]:
                safe_set_column_widths(writer, sheet_name, df_out)

        st.download_button(
            label="Download BVNK Revenue Report",
            data=output_bvnk.getvalue(),
            file_name="bvnk_revenue_report_gmt3.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

        st.session_state["bvnk_summary"] = df_summary_bvnk.copy()
        st.session_state["bvnk_summary"]["Gateway"] = "BVNK"
    elif bvnk_file:
        st.info("Please upload the shared combined Order-list file from the sidebar to classify BVNK paymentIn and overPayment rows.")
    else:
        st.info("Upload the BVNK transaction report and the shared combined Order-list file to generate the GMT+3 revenue report.")


# --- Summary Tab ---
with tab_summary:
    st.header("Combined Gateway Revenue Summary")
    st.write("This tab shows the combined revenue summary from all available gateways.")
    st.info(
        f"Reporting Period: {global_start_date:%d %b %Y} to "
        f"{global_end_date:%d %b %Y} (GMT+3)"
    )
    
    # Collect summaries from session state
    summaries = []
    gateways_processed = []
    
    if 'zen_summary' in st.session_state:
        summaries.append(st.session_state['zen_summary'])
        gateways_processed.append("ZEN")
    
    if 'bp_summary' in st.session_state:
        summaries.append(st.session_state['bp_summary'])
        gateways_processed.append("BridgerPay")
    
    if 'coins_summary' in st.session_state:
        summaries.append(st.session_state['coins_summary'])
        gateways_processed.append("Coins Buy")
    
    if 'confirmo_summary' in st.session_state:
        summaries.append(st.session_state['confirmo_summary'])
        gateways_processed.append("Confirmo")

    if 'binance_summary' in st.session_state:
        summaries.append(st.session_state['binance_summary'])
        gateways_processed.append("Binance Pay")

    if 'payprocc_summary' in st.session_state:
        summaries.append(st.session_state['payprocc_summary'])
        gateways_processed.append("PayProcc")

    if 'bvnk_summary' in st.session_state:
        summaries.append(st.session_state['bvnk_summary'])
        gateways_processed.append("BVNK")

    
    if summaries:
        # Combine all summaries
        df_combined = pd.concat(summaries, ignore_index=True)
        
        # Group by Date, Category, and Gateway
        df_combined_grouped = df_combined.groupby(["Date", "Category", "Gateway"], as_index=False).agg(Revenue=("Revenue", "sum"), Transaction_Count=("Transaction_Count", "sum"))
        
        st.success(f"Showing data from: {', '.join(gateways_processed)}")
        
        # Date-wise total summary
        st.subheader("Date-wise Total Revenue and Transactions")
        df_date_totals = df_combined_grouped.groupby("Date", as_index=False).agg(
            Total_Revenue=("Revenue", "sum"),
            Transaction_Count=("Transaction_Count", "sum")
        ).sort_values("Date")
        st.dataframe(
            df_date_totals.rename(columns={"Total_Revenue": "Total Revenue", "Transaction_Count": "Transaction Count"}),
            use_container_width=True
        )

        # Date-wise gateway summary
        st.subheader("Date-wise Revenue by Gateway")
        df_date_gateway = df_combined_grouped.groupby(["Date", "Gateway"], as_index=False).agg(
            Total_Revenue=("Revenue", "sum"),
            Transaction_Count=("Transaction_Count", "sum")
        ).sort_values(["Date", "Gateway"])
        st.dataframe(
            df_date_gateway.rename(columns={"Total_Revenue": "Total Revenue", "Transaction_Count": "Transaction Count"}),
            use_container_width=True
        )

        # Date-wise category summary
        st.subheader("Date-wise Revenue by Category")
        df_date_category = df_combined_grouped.groupby(["Date", "Category"], as_index=False).agg(
            Total_Revenue=("Revenue", "sum"),
            Transaction_Count=("Transaction_Count", "sum")
        ).sort_values(["Date", "Category"])
        st.dataframe(
            df_date_category.rename(columns={"Total_Revenue": "Total Revenue", "Transaction_Count": "Transaction Count"}),
            use_container_width=True
        )

        # Show combined summary
        st.subheader("Detailed Combined Revenue by Date, Category and Gateway")
        df_detailed_display = df_combined_grouped.rename(columns={"Transaction_Count": "Transaction Count"}).sort_values(["Date", "Category", "Gateway"])
        st.dataframe(df_detailed_display, use_container_width=True)
        
        # Pivot table for better visualization
        st.subheader("Pivot View: Date-wise Revenue and Count")
        df_pivot = df_combined_grouped.pivot_table(
            index='Date', 
            columns=['Category', 'Gateway'], 
            values=['Revenue', 'Transaction_Count'], 
            fill_value=0,
            aggfunc='sum'
        ).reset_index()
        
        st.dataframe(df_pivot, use_container_width=True)
        
        # Total by Gateway
        st.subheader("Total Revenue by Gateway")
        df_gateway_totals = df_combined_grouped.groupby("Gateway", as_index=False).agg(Total_Revenue=("Revenue", "sum"), Transaction_Count=("Transaction_Count", "sum"))
        st.dataframe(df_gateway_totals.rename(columns={"Total_Revenue": "Total Revenue", "Transaction_Count": "Transaction Count"}), use_container_width=True)
        
        # Total by Category
        st.subheader("Total Revenue by Category")
        df_category_totals = df_combined_grouped.groupby("Category", as_index=False).agg(Total_Revenue=("Revenue", "sum"), Transaction_Count=("Transaction_Count", "sum"))
        st.dataframe(df_category_totals.rename(columns={"Total_Revenue": "Total Revenue", "Transaction_Count": "Transaction Count"}), use_container_width=True)
        
        # Grand Total
        grand_total = df_combined_grouped["Revenue"].sum()
        total_transactions = int(df_combined_grouped["Transaction_Count"].sum())
        metric_col1, metric_col2 = st.columns(2)
        metric_col1.metric("Grand Total Revenue", f"${grand_total:,.2f}")
        metric_col2.metric("Total Transactions", f"{total_transactions:,}")
        
        # Download combined summary
        output_summary = io.BytesIO()
        with pd.ExcelWriter(output_summary, engine="xlsxwriter") as writer:
            df_date_totals.to_excel(writer, sheet_name='Date Totals', index=False)
            df_date_gateway.to_excel(writer, sheet_name='Date Gateway', index=False)
            df_date_category.to_excel(writer, sheet_name='Date Category', index=False)
            df_combined_grouped.to_excel(writer, sheet_name='Combined Summary', index=False)
            df_gateway_totals.to_excel(writer, sheet_name='Gateway Totals', index=False)
            df_category_totals.to_excel(writer, sheet_name='Category Totals', index=False)
            safe_set_column_widths(writer, 'Date Totals', df_date_totals)
            safe_set_column_widths(writer, 'Date Gateway', df_date_gateway)
            safe_set_column_widths(writer, 'Date Category', df_date_category)
            safe_set_column_widths(writer, 'Combined Summary', df_combined_grouped)
            safe_set_column_widths(writer, 'Gateway Totals', df_gateway_totals)
            safe_set_column_widths(writer, 'Category Totals', df_category_totals)
        
        st.download_button(
            label="Download Combined Summary Report",
            data=output_summary.getvalue(),
            file_name="combined_gateway_summary.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
    else:
        st.info("Please process at least one gateway (ZEN, BridgerPay, Coins Buy, Confirmo, Binance Pay, PayProcc, or BVNK) to see the combined summary.")
        st.write("**Instructions:**")
        st.write("1. Go to any gateway tab (ZEN, BridgerPay, Coins Buy, Confirmo, Binance Pay, PayProcc, or BVNK)")
        st.write("2. Upload the required files and generate the report")
        st.write("3. Return to this Summary tab to see the combined data")

