import io
import html as html_lib
import re
import unicodedata
from datetime import datetime

import gspread
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from fpdf import FPDF
from google.oauth2.service_account import Credentials


# =====================================================
# CONFIGURATION STREAMLIT
# =====================================================
st.set_page_config(page_title="Showroom Stock & Vente", layout="wide")
st.title("FPA 2026")


# =====================================================
# CONNEXION GOOGLE SHEETS
# =====================================================
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

try:
    creds_dict = st.secrets["google"]
    creds = Credentials.from_service_account_info(creds_dict, scopes=SCOPES)
    client = gspread.authorize(creds)

    SPREADSHEET_ID = "1r4xnyKDaY6jzYGLUORKHlPeGKMCCLkkIx_XvSkIobhc"
    spreadsheet = client.open_by_key(SPREADSHEET_ID)

except Exception as e:
    st.error("Impossible de se connecter à Google Sheets.")
    st.exception(e)
    st.stop()


# =====================================================
# FONCTIONS UTILITAIRES
# =====================================================
def libelle_date_fr(valeur):
    """Formate une date pour le sélecteur de programme de livraison."""
    try:
        return pd.to_datetime(valeur).strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return str(valeur)


def get_records_safe(worksheet):
    """Lit les lignes sans planter si la feuille contient des en-têtes dupliqués."""
    values = worksheet.get_all_values()
    if not values:
        return []

    raw_headers = [str(h).strip() for h in values[0]]
    headers = []
    seen = {}
    for index, header in enumerate(raw_headers):
        base = header or f"Colonne_{index + 1}"
        seen[base] = seen.get(base, 0) + 1
        # Le premier en-tête conserve son nom exact (ex. « Reste »).
        # Les doublons reçoivent un suffixe pour éviter les collisions.
        headers.append(base if seen[base] == 1 else f"{base}_{seen[base]}")

    records = []
    for row in values[1:]:
        padded = row + [""] * max(0, len(headers) - len(row))
        records.append({headers[i]: padded[i] for i in range(len(headers))})
    return records


@st.cache_data(ttl=10)
def load_sheet(sheet_name):
    """Charge une feuille Google Sheets, même si certains en-têtes sont dupliqués."""
    try:
        worksheet = spreadsheet.worksheet(sheet_name)
        return pd.DataFrame(get_records_safe(worksheet))
    except Exception as e:
        st.warning(f"Impossible de charger la feuille « {sheet_name} » : {e}")
        return pd.DataFrame()


def append_row(sheet_name, row):
    """Ajoute une ligne dans une feuille et vide le cache."""
    spreadsheet.worksheet(sheet_name).append_row(row, value_input_option="USER_ENTERED")
    load_sheet.clear()


def ensure_ventes_headers(ws):
    """Garantit les colonnes nécessaires dans Ventes sans écraser les données."""
    headers = ws.row_values(1)
    if not headers:
        raise ValueError("La première ligne de la feuille Ventes doit contenir les en-têtes.")

    # Si une ancienne version utilisait un intitulé proche, on le normalise
    # pour que l'onglet Paiements retrouve exactement la colonne attendue.
    if "Numéro de facture" not in headers:
        idx = next((i for i, h in enumerate(headers)
                    if "facture" in str(h).strip().lower()
                    or "référence" in str(h).strip().lower()
                    or "reference" in str(h).strip().lower()), None)
        if idx is not None:
            ws.update_cell(1, idx + 1, "Numéro de facture")
            headers[idx] = "Numéro de facture"
        else:
            headers.append("Numéro de facture")
            if len(headers) > ws.col_count:
                ws.add_cols(len(headers) - ws.col_count)
            ws.update_cell(1, len(headers), "Numéro de facture")

    for required in ["Vendeur", "Date prévue de livraison", "Remarque"]:
        if required not in headers:
            headers.append(required)
            if len(headers) > ws.col_count:
                ws.add_cols(len(headers) - ws.col_count)
            ws.update_cell(1, len(headers), required)
    return headers


PAYMENT_HEADERS = [
    "Référence paiement", "Référence vente", "Client", "Téléphone",
    "Date paiement", "Montant", "Commentaire", "Enregistré par"
]

def get_payments_worksheet():
    """Crée l'onglet Paiements s'il n'existe pas et vérifie ses en-têtes."""
    try:
        ws = spreadsheet.worksheet("Paiements")
    except Exception:
        ws = spreadsheet.add_worksheet(title="Paiements", rows=1000, cols=len(PAYMENT_HEADERS))
    headers = ws.row_values(1)
    if not headers:
        ws.append_row(PAYMENT_HEADERS, value_input_option="USER_ENTERED")
    else:
        for header in PAYMENT_HEADERS:
            if header not in headers:
                next_col = len(headers) + 1
                if next_col > ws.col_count:
                    ws.add_cols(next_col - ws.col_count)
                ws.update_cell(1, next_col, header)
                headers.append(header)
    return ws

def payment_rows_for_invoice(invoice_ref):
    try:
        ws = get_payments_worksheet()
        records = get_records_safe(ws)
        if not records:
            return pd.DataFrame(columns=PAYMENT_HEADERS)
        df = pd.DataFrame(records)
        if "Référence vente" not in df.columns:
            return pd.DataFrame(columns=PAYMENT_HEADERS)
        return df[df["Référence vente"].astype(str).str.strip() == str(invoice_ref).strip()].copy()
    except Exception:
        return pd.DataFrame(columns=PAYMENT_HEADERS)

def payment_key_for_order(client_name, sale_date):
    """Clé technique basée sur le client et la date de vente, sans numéro de facture."""
    return f"CLIENT::{str(client_name).strip().casefold()}::DATE::{str(sale_date).strip()}"

def append_payment(invoice_ref, client_name, phone, amount, comment, payment_date=None):
    ws = get_payments_worksheet()
    payment_ref = generate_reference("VER")
    values = {
        "Référence paiement": payment_ref,
        "Référence vente": str(invoice_ref),
        "Client": str(client_name),
        "Téléphone": str(phone),
        "Date paiement": payment_date or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "Montant": int(amount),
        "Commentaire": str(comment),
        "Enregistré par": "Showroom",
    }
    # Écriture par nom de colonne : compatible avec les anciennes feuilles
    # Paiements qui contiennent encore une colonne obsolète « Mode paiement ».
    headers = ws.row_values(1)
    row = [values.get(header, "") for header in headers]
    ws.append_row(row, value_input_option="USER_ENTERED")
    load_sheet.clear()
    return payment_ref


def generate_reference(prefix="CHG"):
    return f"{prefix}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"


def to_number(value, default=0):
    """Convertit une valeur en nombre sans provoquer d'erreur."""
    try:
        if pd.isna(value) or value == "":
            return default
        return float(str(value).replace(" ", "").replace(",", "."))
    except (TypeError, ValueError):
        return default


def generate_receipt_pdf(panier, client_info, receipt_number, invoice_number=None):
    """Génère un reçu PDF séparé pour le montant effectivement versé."""
    pdf = FPDF()
    pdf.add_page()

    total_vente_brut = sum(item["Total TTC"] for item in panier)
    remise_globale = sum(to_number(item.get("Remise globale", 0)) for item in panier)
    total_vente = max(total_vente_brut - remise_globale, 0)
    total_verse = sum(item["Payé"] for item in panier)

    pdf.set_font("Arial", "B", 16)
    pdf.cell(190, 10, "NORTH AFRICA ELECTRONICS", ln=True, align="C")
    pdf.ln(8)

    pdf.set_font("Arial", "B", 15)
    pdf.cell(190, 10, "RECU DE VERSEMENT", ln=True, align="C")
    pdf.ln(5)

    pdf.set_font("Arial", size=11)
    pdf.cell(190, 8, f"Numero du recu : {receipt_number}", ln=True)
    pdf.cell(190, 8, f"Date : {datetime.now().strftime('%d/%m/%Y a %H:%M')}", ln=True)
    if invoice_number:
        pdf.cell(190, 8, f"Reference de vente : {invoice_number}", ln=True)

    pdf.ln(5)
    pdf.set_font("Arial", "B", 11)
    pdf.cell(190, 8, "Informations client", ln=True)
    pdf.set_font("Arial", size=11)
    pdf.cell(190, 8, f"Nom : {client_info['Nom']}", ln=True)
    pdf.cell(190, 8, f"Telephone : {client_info['Téléphone']}", ln=True)
    if client_info.get("Adresse"):
        pdf.multi_cell(190, 8, f"Adresse : {client_info['Adresse']}")
    if client_info.get("Vendeur"):
        pdf.cell(190, 8, f"Conseiller vendeur : {client_info['Vendeur']}", ln=True)
    if client_info.get("Date prévue de livraison"):
        date_livraison = str(client_info["Date prévue de livraison"])
        pdf.cell(190, 8, f"Date prévue de livraison : {date_livraison}", ln=True)

    pdf.ln(5)
    pdf.set_font("Arial", size=11)
    pdf.cell(190, 9, f"Montant total de la vente : {total_vente:,.0f} DA", ln=True)
    pdf.set_font("Arial", "B", 13)
    pdf.cell(190, 11, f"MONTANT VERSE : {total_verse:,.0f} DA", border=1, ln=True, align="C")

    pdf.ln(18)
    pdf.cell(95, 10, "Signature du client", align="C")
    pdf.cell(95, 10, "Cachet et signature", ln=True, align="C")
    pdf.ln(20)
    pdf.cell(95, 10, "________________________", align="C")
    pdf.cell(95, 10, "________________________", ln=True, align="C")

    output = pdf.output(dest="S")
    if isinstance(output, str):
        output = output.encode("latin-1")
    return output


def generate_pdf(panier, client_info, sale_number=None):
    """Génère le bon de vente PDF avec son numéro propre."""
    pdf = FPDF()
    pdf.add_page()

    pdf.set_font("Arial", "B", 16)
    pdf.cell(190, 10, "NORTH AFRICA ELECTRONICS", ln=True, align="C")
    pdf.set_font("Arial", "B", 15)
    pdf.cell(190, 11, "CONTACT COMMERCIAL : 0560289836", ln=True, align="C")

    pdf.ln(5)
    pdf.set_font("Arial", "B", 14)
    pdf.cell(190, 10, "BON DE VENTE", ln=True, align="C")

    pdf.set_font("Arial", size=10)
    pdf.cell(190, 8, f"Date : {datetime.now().strftime('%d/%m/%Y')}", ln=True)
    if sale_number:
        pdf.set_font("Arial", "B", 11)
        pdf.cell(190, 9, f"Numero du bon de vente : {sale_number}", ln=True)
        pdf.set_font("Arial", size=10)

    pdf.cell(190, 8, f"Client : {client_info['Nom']}", ln=True)
    pdf.cell(190, 8, f"Téléphone : {client_info['Téléphone']}", ln=True)
    if client_info.get("Adresse"):
        pdf.multi_cell(190, 8, f"Adresse : {client_info['Adresse']}")
    if client_info.get("Vendeur"):
        pdf.cell(190, 8, f"Conseiller vendeur : {client_info['Vendeur']}", ln=True)
    if client_info.get("Date prévue de livraison"):
        date_livraison = str(client_info["Date prévue de livraison"])
        pdf.cell(190, 8, f"Date prévue de livraison : {date_livraison}", ln=True)

    pdf.ln(5)
    pdf.set_font("Arial", "B", 10)
    pdf.cell(85, 9, "Produit", border=1)
    pdf.cell(20, 9, "Qté", border=1, align="C")
    pdf.cell(40, 9, "Prix unitaire TTC", border=1, align="C")
    pdf.cell(45, 9, "Total TTC", border=1, ln=True, align="C")

    pdf.set_font("Arial", size=9)
    total_global = 0

    for item in panier:
        total_global += item["Total TTC"]
        pdf.cell(85, 9, str(item["Produit"])[:42], border=1)
        pdf.cell(20, 9, str(item["Quantité"]), border=1, align="C")
        prix_ttc = item["Total TTC"] / item["Quantité"] if item["Quantité"] else 0
        pdf.cell(40, 9, f"{prix_ttc:,.2f} DA", border=1, align="R")
        pdf.cell(45, 9, f"{item['Total TTC']:,.2f} DA", border=1, ln=True, align="R")

    remise_globale = sum(to_number(item.get("Remise globale", 0)) for item in panier)
    total_net = max(total_global - remise_globale, 0)
    montant_verse = sum(to_number(item.get("Payé", 0)) for item in panier)
    reste_a_payer = max(total_net - montant_verse, 0)

    pdf.set_font("Arial", "B", 10)
    pdf.cell(145, 10, "MONTANT AVANT REMISE", border=1)
    pdf.cell(45, 10, f"{total_global:,.2f} DA", border=1, ln=True, align="R")
    pdf.cell(145, 10, "NET A PAYER APRES REMISE", border=1)
    pdf.cell(45, 10, f"{total_net:,.2f} DA", border=1, ln=True, align="R")
    pdf.cell(145, 10, "MONTANT DEJA VERSE", border=1)
    pdf.cell(45, 10, f"{montant_verse:,.2f} DA", border=1, ln=True, align="R")
    pdf.cell(145, 10, "RESTE A PAYER", border=1)
    pdf.cell(45, 10, f"{reste_a_payer:,.2f} DA", border=1, ln=True, align="R")

    # FPDF 1.x retourne une chaîne ; FPDF 2.x retourne des octets.
    output = pdf.output(dest="S")
    if isinstance(output, str):
        output = output.encode("latin-1")
    return output



def build_print_html(title, client_info, panier, receipt=False, reference="", is_quote=False):
    """Construit une version HTML A4 imprimable (devis, bon de vente ou reçu)."""
    esc = html_lib.escape
    total = sum(to_number(item.get("Total TTC", 0)) for item in panier)
    remise_globale = sum(to_number(item.get("Remise globale", 0)) for item in panier)
    total_net = max(total - remise_globale, 0)
    paid = sum(to_number(item.get("Payé", 0)) for item in panier)
    remaining = max(total_net - paid, 0)
    rows = ""
    if not receipt:
        for item in panier:
            qty = to_number(item.get("Quantité", 0))
            line_total = to_number(item.get("Total TTC", 0))
            unit = line_total / qty if qty else 0
            rows += (
                "<tr>"
                f"<td>{esc(str(item.get('Produit', '')))}</td>"
                f"<td class='center'>{qty:g}</td>"
                f"<td class='right'>{unit:,.2f} DA</td>"
                f"<td class='right'>{line_total:,.2f} DA</td>"
                "</tr>"
            )
    if receipt:
        body = f"""
        <div class="amount-box"><span>MONTANT VERSE</span>
        <strong>{paid:,.0f} DA</strong></div>
        <div class="totals">
          <p>Montant total de la vente : <b>{total_net:,.0f} DA</b></p>
          <p>Mode : <b>Versement reçu</b></p>
        </div>"""
    else:
        payment_details = "" if is_quote else f"""
        <div class="totals">
          <p>Montant versé : <b>{paid:,.0f} DA</b></p>
          <p>Reste à payer : <b>{remaining:,.0f} DA</b></p>
        </div>"""
        body = f"""
        <table><thead><tr><th>Produit</th><th>Qté</th><th>Prix unitaire TTC</th><th>Total TTC</th></tr></thead>
        <tbody>{rows}</tbody></table>
        <div class="totals">
          <p>Montant avant remise : <b>{total:,.0f} DA</b></p>
        </div>
        <div class="total-line">{"TOTAL DU DEVIS" if is_quote else "NET À PAYER APRÈS REMISE"} : <strong>{total_net:,.0f} DA</strong></div>
        {payment_details}"""
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
      body{{font-family:Arial,sans-serif;color:#1f2937;margin:0;background:#eef2f7}}
      .page{{width:190mm;min-height:260mm;margin:18px auto;padding:18mm;background:white;box-sizing:border-box}}
      .top{{background:#142b4a;color:white;padding:22px 25px;border-radius:8px}}
      .brand{{font-size:20px;font-weight:700;letter-spacing:1px}}
      .doc-title{{font-size:24px;font-weight:700;margin-top:16px}}
      .meta{{display:flex;justify-content:space-between;margin:18px 0;color:#536174;font-size:13px}}
      .client{{border:1px solid #d8e0ea;border-radius:7px;padding:14px 17px;margin:18px 0}}
      .client h3{{margin:0 0 9px;color:#142b4a;font-size:14px}}
      .client p{{margin:5px 0;font-size:13px}}
      table{{width:100%;border-collapse:collapse;margin-top:25px;font-size:12px}}
      th{{background:#eaf0f7;color:#142b4a;text-align:left;padding:11px 9px}}
      td{{border-bottom:1px solid #e1e7ef;padding:11px 9px}}
      .center{{text-align:center}} .right{{text-align:right}}
      .total-line{{text-align:right;background:#142b4a;color:white;padding:15px;margin-top:15px;border-radius:5px}}
      .total-line strong{{font-size:18px;margin-left:15px}}
      .amount-box{{margin:35px 0 20px;background:#edf4fb;border:1px solid #cbd9e8;border-radius:8px;text-align:center;padding:25px}}
      .amount-box span{{display:block;color:#536174;font-size:13px;font-weight:700}}
      .amount-box strong{{display:block;color:#142b4a;font-size:28px;margin-top:12px}}
      .totals{{text-align:right;margin-top:18px;font-size:13px}}
      .signatures{{display:flex;justify-content:space-between;margin-top:75px;font-size:12px;text-align:center}}
      .signatures div{{width:42%;border-top:1px solid #8793a3;padding-top:10px}}
      .print-btn{{display:block;margin:16px auto;padding:11px 22px;border:0;border-radius:6px;background:#1769aa;color:white;font-size:14px;cursor:pointer}}
      @media print{{body{{background:white}}.page{{margin:0;width:auto;min-height:auto;padding:0}}.print-btn{{display:none}}}}
    </style></head><body><button class="print-btn" onclick="window.print()">🖨️ Imprimer ce document</button>
    <main class="page"><header class="top"><div class="brand">NORTH AFRICA ELECTRONICS</div>
    <div class="doc-title">{esc(title)}</div>
    <div style="margin:12px auto 4px;font-size:19px;font-weight:800;letter-spacing:.3px;color:#142b4a;border:2px solid #142b4a;border-radius:7px;padding:9px 14px;display:inline-block;">CONTACT COMMERCIAL : 0560289836</div></header>
    <div class="meta"><span>{'Numéro du bon de versement' if receipt else ('Référence du devis' if is_quote else 'Numéro du bon de vente')} : <b>{esc(str(reference or '—'))}</b></span>
    <span>Date : {datetime.now().strftime('%d/%m/%Y')}</span></div>
    <section class="client"><h3>INFORMATIONS CLIENT</h3>
    <p><b>Nom :</b> {esc(str(client_info.get('Nom','')))}</p>
    <p><b>Téléphone :</b> {esc(str(client_info.get('Téléphone','')))}</p>
    <p><b>Adresse :</b> {esc(str(client_info.get('Adresse','')))}</p>
    <p><b>Conseiller vendeur :</b> {esc(str(client_info.get('Vendeur','')))}</p>
    <p><b>Date prévue de livraison :</b> {esc(str(client_info.get('Date prévue de livraison','Non renseignée')))}</p>
    {f"<p><b>Remarque :</b> {esc(str(client_info.get('Remarque','')))}</p>" if client_info.get('Remarque') else ''}</section>
    {body}
    <div class="signatures"><div>Signature du client</div><div>Cachet et signature</div></div>
    </main></body></html>"""


# =====================================================
# DONNÉES PRODUITS
# =====================================================
df_produits = load_sheet("Produits")

if not df_produits.empty and "Produit" in df_produits.columns:
    produits_dispo = (
        df_produits["Produit"]
        .dropna()
        .astype(str)
        .loc[lambda s: s.str.strip() != ""]
        .tolist()
    )
else:
    produits_dispo = []

if not produits_dispo:
    st.warning(
        "Aucun produit trouvé. Vérifiez que la feuille Google Sheets "
        "« Produits » contient les colonnes « Produit » et « Prix unitaire »."
    )

# Liste des conseillers : créer une feuille Google Sheets « Vendeurs »
# avec une colonne A intitulée « Vendeur » et un nom par ligne.
df_vendeurs = load_sheet("Vendeurs")
if not df_vendeurs.empty and "Vendeur" in df_vendeurs.columns:
    vendeurs_disponibles = (
        df_vendeurs["Vendeur"]
        .dropna()
        .astype(str)
        .loc[lambda s: s.str.strip() != ""]
        .drop_duplicates()
        .tolist()
    )
else:
    vendeurs_disponibles = []


# =====================================================
# SESSION STATE
# =====================================================
if "panier" not in st.session_state:
    st.session_state.panier = []

# Dernière vente enregistrée : les documents restent accessibles après les reruns
# Streamlit (clic sur télécharger, changement de widget, etc.) dans la même session.
if "derniere_vente_documents" not in st.session_state:
    st.session_state.derniere_vente_documents = None


def preparer_nouvelle_commande():
    """Réinitialise le formulaire sans toucher aux ventes enregistrées dans Google Sheets."""
    st.session_state.panier = []
    st.session_state.derniere_vente_documents = None
    st.session_state["latest_print_html"] = None
    for key in (
        "vente_produit", "vente_quantite", "vente_vendeur",
        "vente_client_nom", "vente_client_tel", "vente_client_adresse",
        "vente_montant_paye", "vente_montant_paye_global", "vente_remise_globale", "vente_remarque",
    ):
        st.session_state.pop(key, None)


# =====================================================
# NAVIGATION
# =====================================================
tabs = [
    "🚚 Commandes à livrer",
    "💰 Enregistrer Vente",
    "🗂️ Archive des ventes",
    "💳 Paiements clients",
]

tab_choice = st.radio("Choisir un onglet", tabs, horizontal=True)


# =====================================================
# ONGLET — COMMANDES À LIVRER
# =====================================================
if tab_choice == "🚚 Commandes à livrer":
    st.header("🚚 Commandes à livrer")
    st.caption("Consultez les commandes selon leur date prévue de livraison.")

    # Créer la colonne de suivi de livraison si elle n'existe pas encore.
    ws_livraisons = spreadsheet.worksheet("Ventes")
    entetes_livraisons = ws_livraisons.row_values(1)
    if "Statut livraison" not in entetes_livraisons:
        if len(entetes_livraisons) >= ws_livraisons.col_count:
            ws_livraisons.add_cols(1)
        ws_livraisons.update_cell(1, len(entetes_livraisons) + 1, "Statut livraison")
        load_sheet.clear()

    df_livraisons = load_sheet("Ventes")
    if df_livraisons.empty:
        st.info("Aucune commande enregistrée pour le moment.")
    elif "Date prévue de livraison" not in df_livraisons.columns:
        st.warning("La colonne « Date prévue de livraison » est absente de l'onglet Google Sheets « Ventes ».")
    else:
        # Conversion robuste des dates issues de Google Sheets :
        # texte ISO, JJ/MM/AAAA, date/heure, ou numéro de série Sheets/Excel.
        df_livraisons = df_livraisons.copy()

        def convertir_date_livraison(valeur):
            if valeur is None or pd.isna(valeur):
                return pd.NaT
            if isinstance(valeur, (datetime, pd.Timestamp)):
                return pd.Timestamp(valeur).date()
            texte = str(valeur).strip()
            if not texte:
                return pd.NaT
            # Les dates Sheets/Excel peuvent parfois être renvoyées comme numéro.
            try:
                nombre = float(texte.replace(",", "."))
                if 20000 <= nombre <= 80000:
                    return (pd.Timestamp("1899-12-30") + pd.to_timedelta(nombre, unit="D")).date()
            except (ValueError, TypeError, OverflowError):
                pass
            # Formats numériques courants.
            for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y", "%d-%m-%Y", "%d/%m/%Y %H:%M:%S"):
                try:
                    return datetime.strptime(texte, fmt).date()
                except ValueError:
                    continue

            # Format français Google Sheets : « vendredi 25 décembre 2026 ».
            # On retire le jour de la semaine et on convertit le mois français
            # en numéro pour ne pas dépendre de la langue du serveur Streamlit.
            texte_norm = unicodedata.normalize("NFD", texte.lower())
            texte_norm = "".join(c for c in texte_norm if unicodedata.category(c) != "Mn")
            texte_norm = re.sub(r"\s+", " ", texte_norm).strip()
            jours = {"lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"}
            morceaux = texte_norm.split()
            if morceaux and morceaux[0] in jours:
                morceaux = morceaux[1:]
            mois = {
                "janvier": "01", "fevrier": "02", "mars": "03", "avril": "04",
                "mai": "05", "juin": "06", "juillet": "07", "aout": "08",
                "septembre": "09", "octobre": "10", "novembre": "11", "decembre": "12",
            }
            if len(morceaux) >= 3:
                jour_txt, mois_txt, annee_txt = morceaux[0], morceaux[1], morceaux[2]
                if mois_txt in mois:
                    try:
                        return datetime.strptime(f"{int(jour_txt):02d}/{mois[mois_txt]}/{annee_txt}", "%d/%m/%Y").date()
                    except (ValueError, TypeError):
                        pass
            try:
                date_convertie = pd.to_datetime(texte, errors="coerce", dayfirst=True)
                return pd.NaT if pd.isna(date_convertie) else date_convertie.date()
            except (ValueError, TypeError, OverflowError):
                return pd.NaT

        df_livraisons["_date_livraison"] = df_livraisons["Date prévue de livraison"].apply(convertir_date_livraison)
        df_livraisons = df_livraisons[df_livraisons["_date_livraison"].notna()].copy()

        if df_livraisons.empty:
            st.info("Aucune commande ne possède une date prévue de livraison valide.")
            exemples_dates = load_sheet("Ventes")["Date prévue de livraison"].dropna().astype(str).str.strip()
            exemples_dates = exemples_dates[exemples_dates != ""].head(8).tolist()
            if exemples_dates:
                st.caption("Valeurs actuellement trouvées dans cette colonne (pour diagnostic) : " + " | ".join(exemples_dates))
            else:
                st.caption("La colonne existe, mais aucune date n'est renseignée dans les lignes de ventes.")
        else:
            # Sélection de la date et recherche : affichage direct du programme en tableau.
            dates_disponibles = sorted(df_livraisons["_date_livraison"].dropna().unique().tolist())
            libelles_dates = {d: libelle_date_fr(d) for d in dates_disponibles}
            date_selectionnee = st.selectbox(
                "Afficher le programme du :",
                options=dates_disponibles,
                format_func=lambda d: libelles_dates[d],
                index=0,
                key="date_programme_livraison",
            )
            recherche_livraison = st.text_input(
                "Rechercher un client / téléphone / vendeur",
                key="recherche_commande_livraison",
                placeholder="Saisir un nom, téléphone ou vendeur..."
            )
            df_livraisons = df_livraisons[
                df_livraisons["_date_livraison"] == date_selectionnee
            ].copy()

            if recherche_livraison.strip():
                colonnes_recherche = [c for c in ["Nom", "Téléphone", "Vendeur"] if c in df_livraisons.columns]
                if colonnes_recherche:
                    masque = pd.Series(False, index=df_livraisons.index)
                    for colonne in colonnes_recherche:
                        masque |= df_livraisons[colonne].fillna("").astype(str).str.contains(
                            recherche_livraison.strip(), case=False, na=False
                        )
                    df_livraisons = df_livraisons[masque].copy()

            # Harmoniser l'intitulé de l'adresse : certaines versions de la feuille
            # utilisent « Adresse client », « Adresse du client », etc.
            def normaliser_entete(valeur):
                valeur = unicodedata.normalize("NFKD", str(valeur)).encode("ascii", "ignore").decode("ascii")
                return re.sub(r"[^a-z0-9]", "", valeur.lower())

            colonne_adresse = next(
                (c for c in df_livraisons.columns
                 if normaliser_entete(c) in {"adresse", "adresseclient", "adresseduclient", "adresselivraison"}),
                None,
            )
            if colonne_adresse and colonne_adresse != "Adresse":
                df_livraisons["Adresse"] = df_livraisons[colonne_adresse]

            # Regrouper les lignes produits d'une même commande. Le numéro de facture
            # est prioritaire ; à défaut, on utilise date de vente + client + téléphone.
            for col in ["Nom", "Téléphone", "Adresse", "Vendeur", "Produit", "Quantité", "Remarque", "Date", "Reste", "Statut livraison"]:
                if col not in df_livraisons.columns:
                    df_livraisons[col] = ""
            if "Numéro de facture" in df_livraisons.columns:
                refs = df_livraisons["Numéro de facture"].fillna("").astype(str).str.strip()
            else:
                refs = pd.Series("", index=df_livraisons.index)
            df_livraisons["_commande_livraison"] = refs
            sans_reference = df_livraisons["_commande_livraison"] == ""
            df_livraisons.loc[sans_reference, "_commande_livraison"] = (
                df_livraisons.loc[sans_reference, "Date"].fillna("").astype(str) + "|" +
                df_livraisons.loc[sans_reference, "Nom"].fillna("").astype(str) + "|" +
                df_livraisons.loc[sans_reference, "Téléphone"].fillna("").astype(str)
            )

            commandes_livraison = []
            for _, lignes_cmd in df_livraisons.groupby("_commande_livraison", sort=False):
                premiere = lignes_cmd.iloc[0]
                produits_cmd = []
                for _, ligne in lignes_cmd.iterrows():
                    produit_nom = str(ligne.get("Produit", "")).strip()
                    quantite = to_number(ligne.get("Quantité", 0))
                    if produit_nom:
                        produits_cmd.append(f"{produit_nom} × {quantite:g}")
                reste_commande = sum(to_number(v) for v in lignes_cmd["Reste"])
                statuts_commande = [str(v).strip() for v in lignes_cmd["Statut livraison"].tolist() if str(v).strip()]
                statut_commande = statuts_commande[0] if statuts_commande else "À livrer"
                lignes_feuille = [int(i) + 2 for i in lignes_cmd.index]
                commandes_livraison.append({
                    "Nom et prénom": str(premiere.get("Nom", "")),
                    "Téléphone": str(premiere.get("Téléphone", "")),
                    "Produits à livrer": "\n".join(produits_cmd),
                    "Reste à payer": f"{reste_commande:,.0f} DA",
                    "Adresse": str(premiere.get("Adresse", "")),
                    "Statut": statut_commande,
                    "_date_tri": premiere["_date_livraison"],
                    "_lignes_feuille": lignes_feuille,
                })

            commandes_livraison.sort(key=lambda x: x["_date_tri"])
            st.divider()
            st.metric("Nombre de commandes à livrer", len(commandes_livraison))
            if commandes_livraison:
                tableau_livraison = pd.DataFrame([
                    {k: v for k, v in commande.items() if not k.startswith("_")}
                    for commande in commandes_livraison
                ])
                st.dataframe(tableau_livraison, use_container_width=True, hide_index=True)

                st.divider()
                st.subheader("Mettre à jour le statut d'une livraison")
                choix_commandes = {
                    f"{c['Nom et prénom']} — {c['Téléphone']} — {c['Produits à livrer'].replace(chr(10), ', ')}": i
                    for i, c in enumerate(commandes_livraison)
                }
                choix_libelle = st.selectbox(
                    "Sélectionner la commande",
                    options=list(choix_commandes.keys()),
                    key="commande_statut_livraison",
                )
                commande_selectionnee = commandes_livraison[choix_commandes[choix_libelle]]
                statuts_possibles = ["À livrer", "En cours de livraison", "Livré"]
                statut_actuel = commande_selectionnee["Statut"]
                index_statut = statuts_possibles.index(statut_actuel) if statut_actuel in statuts_possibles else 0
                nouveau_statut = st.selectbox(
                    "Nouveau statut", options=statuts_possibles, index=index_statut,
                    key="nouveau_statut_livraison",
                )
                if st.button("Enregistrer le statut", type="primary", key="btn_enregistrer_statut_livraison"):
                    try:
                        col_statut = entetes_livraisons.index("Statut livraison") + 1
                        for numero_ligne in commande_selectionnee["_lignes_feuille"]:
                            ws_livraisons.update_cell(numero_ligne, col_statut, nouveau_statut)
                        load_sheet.clear()
                        st.success(f"Statut mis à jour : {nouveau_statut}")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Impossible de mettre à jour le statut : {e}")
            else:
                st.info("Aucune commande trouvée pour cette période et cette recherche.")


# =====================================================
# ONGLET 2 — ENREGISTRER UNE VENTE
# =====================================================
if tab_choice == "💰 Enregistrer Vente":
    st.header("Enregistrer une vente")

    if produits_dispo:
        st.subheader("Produit vendu")

        col1, col2 = st.columns(2)
        with col1:
            produit = st.selectbox("Produit vendu *", produits_dispo, key="vente_produit")
            quantite = st.number_input("Quantité *", min_value=1, step=1, key="vente_quantite")

        prix_unitaire = 0.0
        if (
            not df_produits.empty
            and "Prix unitaire" in df_produits.columns
        ):
            lignes = df_produits.loc[df_produits["Produit"].astype(str) == produit]
            if not lignes.empty:
                prix_unitaire = to_number(lignes.iloc[0]["Prix unitaire"])

        total_ht = prix_unitaire * int(quantite)
        total_ttc = int(round(total_ht * 1.19, 0))

        with col2:
            st.metric("Prix unitaire HT", f"{prix_unitaire:,.2f} DA")
            st.metric("Total TTC (TVA 19 %)", f"{total_ttc:,.0f} DA")

        st.divider()
        st.subheader("Attribution du vendeur")

        if vendeurs_disponibles:
            vendeurs_selectionnes = st.multiselect(
                "Conseiller(s) vendeur(s) *",
                options=vendeurs_disponibles,
                key="vente_vendeur",
                placeholder="Sélectionner un ou plusieurs vendeurs",
                help="Vous pouvez sélectionner plusieurs vendeurs pour une même vente.",
            )
        else:
            vendeurs_saisis = st.text_input(
                "Nom(s) du/des vendeur(s) *",
                placeholder="Saisir les noms des vendeurs séparés par une virgule",
                help="Pour obtenir une sélection multiple, crée une feuille Google Sheets « Vendeurs » avec une colonne « Vendeur ».",
                key="vente_vendeur_saisie",
            )
            vendeurs_selectionnes = [nom.strip() for nom in vendeurs_saisis.split(",") if nom.strip()]
        vendeur = ", ".join(vendeurs_selectionnes)

        st.divider()
        st.subheader("Informations client")

        client_nom = st.text_input("Nom du client *", key="vente_client_nom")
        client_tel = st.text_input("Contact téléphone *", key="vente_client_tel")
        client_adresse = st.text_input("Adresse *", key="vente_client_adresse")
        date_prevue_livraison = st.date_input(
            "Date prévue de livraison",
            value=datetime.today().date(),
            key="vente_date_prevue_livraison",
            help="Date souhaitée ou convenue avec le client pour la livraison."
        )

        if st.button("➕ Ajouter au panier"):
            if (
                not vendeurs_selectionnes
                or not client_nom.strip()
                or not client_tel.strip()
                or not client_adresse.strip()
            ):
                st.error(
                    "Merci de remplir le vendeur et les trois champs obligatoires du client : "
                    "nom, téléphone et adresse."
                )
            else:
                st.session_state.panier.append(
                    {
                        "Produit": produit,
                        "Quantité": int(quantite),
                        "Prix": float(prix_unitaire),
                        "Total TTC": int(total_ttc),
                        # Le paiement est saisi une seule fois au niveau du panier complet.
                        "Payé": 0,
                        "Reste": 0,
                        "Nom": client_nom.strip(),
                        "Téléphone": client_tel.strip(),
                        "Adresse": client_adresse.strip(),
                        "Vendeur": vendeur,
                        "Date prévue de livraison": date_prevue_livraison.strftime("%Y-%m-%d"),
                    }
                )
                st.success("Produit ajouté au panier.")

        if st.session_state.panier:
            st.divider()
            st.subheader("🧺 Panier")

            df_panier = pd.DataFrame(st.session_state.panier)
            st.dataframe(df_panier, use_container_width=True, hide_index=True)

            remarque_commande = st.text_area(
                "Remarque",
                placeholder="Saisir une remarque concernant cette commande...",
                key="vente_remarque",
                help="Cette remarque sera enregistrée dans la colonne « Remarque » de Google Sheets, une seule fois par commande.",
            )

            total_panier = sum(item["Total TTC"] for item in st.session_state.panier)

            remise_globale = st.number_input(
                "Remise globale sur la commande (DA)",
                min_value=0,
                value=0,
                step=500,
                key="vente_remise_globale",
                help="Saisir ici le montant total de la remise accordée sur l'ensemble du bon de vente. "
                     "Le document affichera le montant avant remise et le net à payer, sans afficher la remise."
            )
            net_a_payer = max(total_panier - int(remise_globale), 0)

            st.subheader("💳 Versement global de la commande")
            st.caption(
                "Saisissez ici le montant total reçu du client pour l'ensemble du panier, "
                "quel que soit le nombre de produits. Ce montant ne sera pas réparti par produit."
            )
            montant_verse_global = st.number_input(
                "Montant total versé par le client (DA)",
                min_value=0,
                value=0,
                step=1000,
                key="vente_montant_paye_global",
            )
            reste_a_payer = max(net_a_payer - int(montant_verse_global), 0)

            col1, col2, col3 = st.columns(3)
            col1.metric("Montant avant remise", f"{total_panier:,.0f} DA")
            col2.metric("Net à payer après remise", f"{net_a_payer:,.0f} DA")
            col3.metric("Montant versé global", f"{montant_verse_global:,.0f} DA")
            st.caption(f"Reste à payer après remise : {reste_a_payer:,.0f} DA")

            col_quote, col_validate, col_clear = st.columns(3)

            with col_quote:
                imprimer_devis = st.button("🧾 Imprimer un devis", use_container_width=True)

            with col_validate:
                valider_vente = st.button("✅ Enregistrer la vente", type="primary", use_container_width=True)

            with col_clear:
                annuler_panier = st.button("🗑️ Vider le panier", use_container_width=True)

            # Le devis est généré depuis le panier sans écrire dans Google Sheets.
            if imprimer_devis:
                panier_devis = [dict(item) for item in st.session_state.panier]
                for index_doc, ligne_doc in enumerate(panier_devis):
                    ligne_doc["Remise globale"] = int(remise_globale) if index_doc == 0 else 0
                    ligne_doc["Payé"] = 0
                client_devis = dict(panier_devis[0])
                client_devis["Remarque"] = remarque_commande
                reference_devis = generate_reference("DEV")
                st.session_state["latest_print_html"] = build_print_html(
                    "DEVIS", client_devis, panier_devis,
                    receipt=False, reference=reference_devis, is_quote=True
                )
                st.session_state["latest_print_is_quote"] = True

            # Afficher le devis directement ici, même si aucune vente n'est enregistrée.
            if st.session_state.get("latest_print_is_quote"):
                st.subheader("📄 Aperçu du devis")
                components.html(st.session_state["latest_print_html"], height=850, scrolling=True)

            if annuler_panier:
                st.session_state.panier = []
                st.rerun()

            if valider_vente:
                try:
                    remise_globale = int(st.session_state.get("vente_remise_globale", 0) or 0)
                    total_brut_commande = sum(item["Total TTC"] for item in st.session_state.panier)
                    total_paye_commande = int(st.session_state.get("vente_montant_paye_global", 0) or 0)
                    net_commande = max(total_brut_commande - remise_globale, 0)

                    if remise_globale > total_brut_commande:
                        raise ValueError("La remise globale ne peut pas dépasser le montant total de la commande.")
                    if total_paye_commande > net_commande:
                        raise ValueError(
                            "Le montant déjà saisi comme encaissé dépasse le net à payer après remise. "
                            "Corrige le montant versé ou la remise."
                        )

                    # Charger les ventes existantes avant de calculer le prochain numéro.
                    # df_ventes n'est pas défini dans cet onglet : on le récupère ici
                    # directement depuis Google Sheets.
                    # Référence du bon de vente : lecture DIRECTE de Google Sheets
                    # (sans cache Streamlit), afin de récupérer le dernier numéro réellement enregistré.
                    date_reference = datetime.now().strftime("%Y%m%d")
                    prefixe_reference = f"BV-{date_reference}-"
                    worksheet_ventes = spreadsheet.worksheet("Ventes")
                    entetes = ensure_ventes_headers(worksheet_ventes)
                    colonne_reference = entetes.index("Numéro de facture") + 1

                    # col_values() relit les valeurs actuelles de la colonne directement
                    # depuis Google Sheets, contrairement à load_sheet() qui est en cache.
                    references_existantes = worksheet_ventes.col_values(colonne_reference)[1:]
                    numeros_jour = []
                    for valeur in references_existantes:
                        valeur = str(valeur).strip()
                        if valeur.startswith(prefixe_reference):
                            suffixe = valeur[len(prefixe_reference):].strip()
                            if suffixe.isdigit():
                                numeros_jour.append(int(suffixe))

                    dernier_num_jour = max(numeros_jour, default=0)
                    prochain_num = f"{prefixe_reference}{dernier_num_jour + 1:03d}"

                    # Ajouter une colonne dédiée à la remise globale si elle n'existe pas.
                    # La remise est stockée une seule fois (sur la première ligne de la commande).
                    entetes_ventes = worksheet_ventes.row_values(1)
                    if "Remise globale" not in entetes_ventes:
                        nouvelle_colonne = len(entetes_ventes) + 1
                        # Google Sheets limite actuellement la feuille à 21 colonnes.
                        # Agrandir la grille avant d'écrire en colonne V (22).
                        nombre_colonnes_actuel = worksheet_ventes.col_count
                        if nouvelle_colonne > nombre_colonnes_actuel:
                            worksheet_ventes.add_cols(nouvelle_colonne - nombre_colonnes_actuel)
                        worksheet_ventes.update_cell(1, nouvelle_colonne, "Remise globale")

                    date_vente_commande = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    for index_item, item in enumerate(st.session_state.panier):
                        # Le reste global est conservé sur la première ligne de la commande
                        # pour éviter de compter plusieurs fois la remise dans l'archive.
                        reste_ligne = int(net_commande - total_paye_commande) if index_item == 0 else 0
                        remise_ligne = remise_globale if index_item == 0 else 0
                        valeurs_vente = {
                            "Date": date_vente_commande,
                            "Nom": item["Nom"],
                            "Email": "",
                            "Téléphone": item["Téléphone"],
                            "RC": "",
                            "NIF": "",
                            "ART": "",
                            "Adresse": item["Adresse"],
                            "Produit": item["Produit"],
                            "Quantité": item["Quantité"],
                            "Prix": item["Prix"],
                            "Total TTC": item["Total TTC"],
                            "Payé": total_paye_commande if index_item == 0 else 0,
                            "Reste": reste_ligne,
                            "Numéro de facture": prochain_num,
                            "Vendeur": item["Vendeur"],
                            "Remise globale": remise_ligne,
                            "Date prévue de livraison": item.get("Date prévue de livraison", ""),
                            "Remarque": remarque_commande if index_item == 0 else "",
                        }
                        # Écrire selon les en-têtes réels de la feuille pour éviter
                        # tout décalage si des colonnes supplémentaires existent.
                        headers_actuels = worksheet_ventes.row_values(1)
                        row = [valeurs_vente.get(h, "") for h in headers_actuels]
                        worksheet_ventes.append_row(row, value_input_option="USER_ENTERED")

                    if total_paye_commande > 0:
                        append_payment(
                            payment_key_for_order(st.session_state.panier[0]["Nom"], date_vente_commande),
                            st.session_state.panier[0]["Nom"],
                            st.session_state.panier[0]["Téléphone"],
                            total_paye_commande,
                            "Versement global encaissé à la création de la commande",
                        )

                    # Sauvegarder une copie de la vente en session pour pouvoir
                    # imprimer/télécharger les documents séparément, sans ressaisir.
                    panier_enregistre = [dict(item) for item in st.session_state.panier]

                    # Remise et versement globaux : stockés une seule fois sur la première ligne.
                    for index_doc, ligne_doc in enumerate(panier_enregistre):
                        ligne_doc["Remise globale"] = remise_globale if index_doc == 0 else 0
                        ligne_doc["Payé"] = total_paye_commande if index_doc == 0 else 0
                        ligne_doc["Reste"] = max(net_commande - total_paye_commande, 0) if index_doc == 0 else 0

                    client_info = dict(panier_enregistre[0])
                    client_info["Remarque"] = remarque_commande
                    total_verse = sum(item["Payé"] for item in panier_enregistre)

                    numero_recu = generate_reference("VER")
                    date_vente = datetime.now().strftime("%Y%m%d-%H%M%S")

                    st.session_state.derniere_vente_documents = {
                        "panier": panier_enregistre,
                        "client": client_info,
                        "numero_facture": prochain_num,
                        "numero_recu": numero_recu,
                        "date_fichier": date_vente,
                        "total_verse": total_verse,
                    }

                    st.session_state.panier = []
                    load_sheet.clear()
                    st.success(
                        "Vente enregistrée avec succès. "
                        "Les documents sont disponibles ci-dessous."
                    )

                except Exception as e:
                    st.error(f"Erreur lors de l'enregistrement de la vente : {e}")

        # Zone indépendante des boutons d'enregistrement :
        # chaque document peut être téléchargé à tout moment, plusieurs fois.
        documents = st.session_state.derniere_vente_documents
        if documents:
            st.divider()
            st.subheader("📄 Documents de la dernière vente enregistrée")
            st.caption(
                "Tu peux télécharger chaque document séparément, autant de fois que nécessaire. "
                "Le téléchargement ne réenregistre pas la vente."
            )

            bon_vente_pdf = generate_pdf(
                documents["panier"],
                documents["client"],
                documents["numero_facture"],
            )

            col_doc1, col_doc2 = st.columns(2)
            with col_doc1:
                st.download_button(
                    "📄 Télécharger le bon de vente",
                    data=bon_vente_pdf,
                    file_name=f"bon_vente_{documents['numero_facture'].replace('/', '-')}.pdf",
                    mime="application/pdf",
                    key="download_sale_document_persistent",
                    use_container_width=True,
                )
                if st.button("🖨️ Imprimer le bon de vente", key="print_latest_sale", use_container_width=True):
                    st.session_state["latest_print_html"] = build_print_html(
                        "BON DE VENTE", documents["client"], documents["panier"],
                        receipt=False, reference=documents["numero_facture"]
                    )

            with col_doc2:
                recu_pdf = generate_receipt_pdf(
                        documents["panier"],
                        documents["client"],
                        documents["numero_recu"],
                        documents["numero_facture"] or None,
                    )
                st.download_button(
                    "🧾 Télécharger le bon de versement",
                    data=recu_pdf,
                    file_name=f"bon_versement_{documents['numero_recu']}.pdf",
                    mime="application/pdf",
                    key="download_payment_receipt_persistent",
                    use_container_width=True,
                )
                if st.button("🖨️ Imprimer le bon de versement", key="print_latest_receipt", use_container_width=True):
                    st.session_state["latest_print_html"] = build_print_html(
                        "BON DE VERSEMENT", documents["client"], documents["panier"],
                        receipt=True, reference=documents["numero_recu"]
                    )

            if st.session_state.get("latest_print_html"):
                st.subheader("Aperçu du document à imprimer")
                components.html(st.session_state["latest_print_html"], height=850, scrolling=True)

            st.divider()
            st.success("La commande est enregistrée. Tu peux commencer une nouvelle commande sans perdre celle-ci dans l'archive.")
            st.button(
                "➕ Nouvelle commande",
                key="start_new_order",
                type="primary",
                use_container_width=True,
                on_click=preparer_nouvelle_commande,
            )


# =====================================================
# ONGLET — ARCHIVE CLIENTS ET IMPRESSION DES DOCUMENTS
# =====================================================
elif tab_choice == "🗂️ Archive des ventes":
    st.header("🗂️ Archive des ventes")
    st.caption("Recherchez un client, consultez ses commandes et réimprimez les documents de vente.")

    df_archive = load_sheet("Ventes")
    if df_archive.empty:
        st.info("Aucune vente enregistrée pour le moment.")
    elif "Nom" not in df_archive.columns:
        st.error("La feuille « Ventes » doit contenir une colonne « Nom ».")
    else:
        archive = df_archive.copy()
        for col in ["Nom", "Téléphone", "Adresse", "Produit", "Vendeur"]:
            if col not in archive.columns:
                archive[col] = ""
        archive["Nom"] = archive["Nom"].fillna("").astype(str)
        archive["Téléphone"] = archive["Téléphone"].fillna("").astype(str)
        archive = archive[(archive["Nom"].str.strip() != "")]

        if archive.empty:
            st.info("Aucun client trouvé dans l'historique.")
        else:
            clients = archive[["Nom", "Téléphone"]].drop_duplicates()
            clients = clients.sort_values(["Nom", "Téléphone"])
            options_clients = {
                f"{r['Nom']} — {r['Téléphone']}": (r["Nom"], r["Téléphone"])
                for _, r in clients.iterrows()
            }
            selected_client = st.selectbox("Rechercher / sélectionner un client", list(options_clients.keys()))
            nom_client, tel_client = options_clients[selected_client]
            ventes_client = archive[
                (archive["Nom"] == nom_client) &
                (archive["Téléphone"] == tel_client)
            ].copy()

            st.subheader(f"Historique de {nom_client}")
            st.caption(f"{len(ventes_client)} ligne(s) de vente enregistrée(s).")

            # Une commande est identifiée par le nom du client et la date/heure
            # commune à toutes ses lignes produits. Aucun numéro de facture n'est requis.
            if "Date" not in ventes_client.columns:
                ventes_client["Date"] = "Date inconnue"
            ventes_client["_commande"] = ventes_client["Date"].fillna("").astype(str)

            if "Date" in ventes_client.columns:
                ventes_client = ventes_client.sort_values("Date", ascending=False)

            for idx, (commande_ref, lignes) in enumerate(ventes_client.groupby("_commande", sort=False)):
                premiere = lignes.iloc[0]
                date_cmd = str(premiere.get("Date", ""))
                total_brut_cmd = sum(to_number(v) for v in lignes.get("Total TTC", pd.Series(dtype=float)))
                remise_cmd = sum(to_number(v) for v in lignes.get("Remise globale", pd.Series(dtype=float)))
                total_cmd = max(total_brut_cmd - remise_cmd, 0)
                paye_historique = sum(to_number(v) for v in lignes.get("Payé", pd.Series(dtype=float)))
                cle_paiement = payment_key_for_order(nom_client, date_cmd)
                paiements_commande = payment_rows_for_invoice(cle_paiement)
                paye_cmd = (
                    sum(to_number(v) for v in paiements_commande.get("Montant", pd.Series(dtype=float)))
                    if not paiements_commande.empty else paye_historique
                )
                reste_enregistre = sum(to_number(v) for v in lignes.get("Reste", pd.Series(dtype=float)))
                with st.container(border=True):
                    st.markdown(f"**Commande du {date_cmd}**")
                    st.caption(f"Date : {date_cmd} · {len(lignes)} produit(s)")
                    reste_cmd = max(total_cmd - paye_cmd, 0)
                    c1, c2, c3 = st.columns(3)
                    c1.metric("Total TTC", f"{total_cmd:,.0f} DA")
                    c2.metric("Montant versé", f"{paye_cmd:,.0f} DA")
                    c3.metric("Reste à payer", f"{reste_cmd:,.0f} DA")

                    panier_archive = []
                    for _, ligne in lignes.iterrows():
                        panier_archive.append({
                            "Produit": str(ligne.get("Produit", "")),
                            "Quantité": to_number(ligne.get("Quantité", 0)),
                            "Total TTC": to_number(ligne.get("Total TTC", 0)),
                            "Payé": to_number(ligne.get("Payé", 0)),
                            "Reste": to_number(ligne.get("Reste", 0)),
                            "Remise globale": to_number(ligne.get("Remise globale", 0)),
                        })
                    client_archive = {
                        "Nom": nom_client,
                        "Téléphone": tel_client,
                        "Adresse": str(premiere.get("Adresse", "")),
                        "Vendeur": str(premiere.get("Vendeur", "")),
                        "Date prévue de livraison": str(premiere.get("Date prévue de livraison", "")),
                        "Remarque": str(premiere.get("Remarque", "")),
                    }
                    col_sale, col_receipt = st.columns(2)
                    with col_sale:
                        if st.button("🖨️ Imprimer bon de vente", key=f"print_sale_archive_{idx}", use_container_width=True):
                            st.session_state["archive_print_html"] = build_print_html(
                                "BON DE VENTE", client_archive, panier_archive,
                                receipt=False, reference=f"{nom_client} - {date_cmd}"
                            )
                    with col_receipt:
                        if st.button("🖨️ Imprimer bon de versement", key=f"print_receipt_archive_{idx}", use_container_width=True):
                            panier_recu = [dict(x) for x in panier_archive]
                            for i, item_recu in enumerate(panier_recu):
                                item_recu["Payé"] = paye_cmd if i == 0 else 0
                            st.session_state["archive_print_html"] = build_print_html(
                                "BON DE VERSEMENT", client_archive, panier_recu,
                                receipt=True, reference=f"{nom_client} - {date_cmd}"
                            )

            if st.session_state.get("archive_print_html"):
                st.divider()
                st.subheader("Aperçu du document à imprimer")
                components.html(st.session_state["archive_print_html"], height=850, scrolling=True)


# =====================================================
# =====================================================
# ONGLET — PAIEMENTS CLIENTS
# =====================================================
elif tab_choice == "💳 Paiements clients":
    st.header("💳 Paiements clients")
    st.caption("Sélectionnez d'abord le client, puis choisissez sa commande selon la date et les produits. Le numéro de facture n'est pas utilisé pour retrouver la vente.")

    df_ventes_paiement = load_sheet("Ventes")
    if df_ventes_paiement.empty:
        st.info("Aucune vente enregistrée.")
    elif "Nom" not in df_ventes_paiement.columns or "Date" not in df_ventes_paiement.columns:
        st.error("La feuille « Ventes » doit contenir au minimum les colonnes « Nom » et « Date ».")
    else:
        ventes_p = df_ventes_paiement.copy()
        for col in ["Nom", "Téléphone", "Adresse", "Vendeur", "Produit", "Date prévue de livraison"]:
            if col not in ventes_p.columns:
                ventes_p[col] = ""
        ventes_p["Nom"] = ventes_p["Nom"].fillna("").astype(str).str.strip()
        ventes_p["Date"] = ventes_p["Date"].fillna("").astype(str).str.strip()
        ventes_p = ventes_p[(ventes_p["Nom"] != "") & (ventes_p["Date"] != "")]

        commandes = []
        # Les lignes d'une même vente partagent la même date/heure d'enregistrement.
        for (client_nom, date_cmd), lignes_cmd in ventes_p.groupby(["Nom", "Date"], sort=False, dropna=False):
            premiere = lignes_cmd.iloc[0]
            brut = sum(to_number(x) for x in lignes_cmd.get("Total TTC", pd.Series(dtype=float)))
            remise = sum(to_number(x) for x in lignes_cmd.get("Remise globale", pd.Series(dtype=float)))
            net = max(brut - remise, 0)
            cle_paiement = payment_key_for_order(client_nom, date_cmd)
            ledger = payment_rows_for_invoice(cle_paiement)
            deja_paye = (
                sum(to_number(x) for x in ledger["Montant"])
                if not ledger.empty
                else sum(to_number(x) for x in lignes_cmd.get("Payé", pd.Series(dtype=float)))
            )
            produits_commande = ", ".join(
                f"{str(r.get('Produit', '')).strip()} (x{to_number(r.get('Quantité', 0)):g})"
                for _, r in lignes_cmd.iterrows() if str(r.get("Produit", "")).strip()
            )
            commandes.append({
                "Clé": cle_paiement,
                "Client": client_nom,
                "Téléphone": str(premiere.get("Téléphone", "")),
                "Adresse": str(premiere.get("Adresse", "")),
                "Vendeur": str(premiere.get("Vendeur", "")),
                "Date": date_cmd,
                "Date prévue de livraison": str(premiere.get("Date prévue de livraison", "")),
                "Produits": produits_commande,
                "Total brut": brut,
                "Remise": remise,
                "Net à payer": net,
                "Déjà payé": deja_paye,
                "Reste": max(net - deja_paye, 0),
                "Lignes": [int(i) for i in lignes_cmd.index],
            })

        df_commandes = pd.DataFrame(commandes)
        if df_commandes.empty:
            st.info("Aucune commande exploitable trouvée.")
        else:
            c1, c2, c3 = st.columns(3)
            c1.metric("Total des ventes nettes", f"{df_commandes['Net à payer'].sum():,.0f} DA")
            c2.metric("Total encaissé", f"{df_commandes['Déjà payé'].sum():,.0f} DA")
            c3.metric("Reste à encaisser", f"{df_commandes['Reste'].sum():,.0f} DA")

            impayees = df_commandes[df_commandes["Reste"] > 0].copy()
            st.subheader("Commandes avec un solde restant")
            if impayees.empty:
                st.success("Toutes les commandes sont soldées.")
            else:
                st.dataframe(
                    impayees[["Client", "Date", "Date prévue de livraison", "Produits", "Net à payer", "Déjà payé", "Reste"]],
                    use_container_width=True, hide_index=True
                )

            st.divider()
            st.subheader("Enregistrer un nouveau versement")
            noms_clients = sorted(impayees["Client"].dropna().astype(str).unique().tolist())
            if not noms_clients:
                st.info("Aucun client n'a de solde à régler actuellement.")
            else:
                client_selectionne = st.selectbox("1. Sélectionner le client", noms_clients)
                commandes_client = impayees[impayees["Client"] == client_selectionne].copy()
                commandes_client["Libellé"] = commandes_client.apply(
                    lambda r: f"Vente du {r['Date']} | {r['Produits']} | Reste : {r['Reste']:,.0f} DA",
                    axis=1
                )
                libelles = commandes_client["Libellé"].tolist()
                choix_commande = st.selectbox("2. Choisir la commande", libelles)
                commande = commandes_client[commandes_client["Libellé"] == choix_commande].iloc[0].to_dict()

                a, b, c = st.columns(3)
                a.metric("Net à payer", f"{commande['Net à payer']:,.0f} DA")
                b.metric("Déjà payé", f"{commande['Déjà payé']:,.0f} DA")
                c.metric("Solde restant", f"{commande['Reste']:,.0f} DA")
                st.caption(f"Produits : {commande['Produits']} · Date prévue de livraison : {commande['Date prévue de livraison'] or 'Non renseignée'}")

                with st.form("form_nouveau_paiement"):
                    date_paiement = st.date_input("Date du versement", value=datetime.today().date())
                    montant_nouveau = st.number_input(
                        "Montant payé par le client (DA)", min_value=1,
                        max_value=max(int(commande["Reste"]), 1),
                        value=max(1, int(commande["Reste"])), step=1000
                    )
                    commentaire_nouveau = st.text_input(
                        "Commentaire", placeholder="Ex. : règlement du solde à la livraison"
                    )
                    valider_paiement = st.form_submit_button("💾 Enregistrer le versement", type="primary")

                if valider_paiement:
                    try:
                        if montant_nouveau <= 0 or montant_nouveau > commande["Reste"]:
                            raise ValueError("Le montant doit être supérieur à zéro et ne peut pas dépasser le solde restant.")

                        cle_paiement = commande["Clé"]
                        historique = payment_rows_for_invoice(cle_paiement)
                        if historique.empty and commande["Déjà payé"] > 0:
                            append_payment(
                                cle_paiement, commande["Client"], commande["Téléphone"],
                                commande["Déjà payé"],
                                "Reprise de l'acompte initial d'une vente antérieure"
                            )

                        date_str = date_paiement.strftime("%Y-%m-%d")
                        ref_versement = append_payment(
                            cle_paiement, commande["Client"], commande["Téléphone"],
                            int(montant_nouveau),
                            commentaire_nouveau.strip() or "Versement client", date_str
                        )

                        # Mise à jour uniquement des lignes de cette vente, identifiées
                        # par le nom du client et la date/heure de vente.
                        ws = spreadsheet.worksheet("Ventes")
                        headers = ws.row_values(1)
                        records = get_records_safe(ws)
                        idx_paid = headers.index("Payé") + 1 if "Payé" in headers else None
                        idx_balance = headers.index("Reste") + 1 if "Reste" in headers else None
                        if not idx_paid or not idx_balance:
                            raise ValueError("Les colonnes « Payé » et/ou « Reste » sont introuvables dans la feuille Ventes.")

                        matching_rows = []
                        for row_num, rec in enumerate(records, start=2):
                            if (str(rec.get("Nom", "")).strip().casefold() == str(commande["Client"]).strip().casefold()
                                and str(rec.get("Date", "")).strip() == str(commande["Date"]).strip()):
                                matching_rows.append(row_num)
                        if not matching_rows:
                            raise ValueError("Aucune ligne de cette commande n'a été retrouvée dans la feuille Ventes.")

                        total_paid = commande["Déjà payé"] + int(montant_nouveau)
                        new_balance = max(commande["Net à payer"] - total_paid, 0)
                        for pos, row_num in enumerate(matching_rows):
                            ws.update_cell(row_num, idx_paid, total_paid if pos == 0 else 0)
                            ws.update_cell(row_num, idx_balance, new_balance if pos == 0 else 0)
                        load_sheet.clear()

                        client_doc = {
                            "Nom": commande["Client"], "Téléphone": commande["Téléphone"],
                            "Adresse": commande["Adresse"], "Vendeur": commande["Vendeur"]
                        }
                        basket_receipt = [{
                            "Produit": "Versement client", "Quantité": 1,
                            "Total TTC": commande["Net à payer"],
                            "Payé": int(montant_nouveau), "Reste": new_balance,
                            "Remise globale": 0
                        }]
                        st.session_state["dernier_recu_paiement"] = {
                            "numero": ref_versement, "vente": cle_paiement,
                            "client": client_doc, "panier": basket_receipt,
                            "montant": int(montant_nouveau), "date": date_str,
                            "reste": new_balance
                        }
                        st.success(f"Versement enregistré. Référence du reçu : {ref_versement}")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erreur lors de l'enregistrement du versement : {e}")

        st.divider()
        st.subheader("Historique détaillé des versements")
        try:
            df_paiements = load_sheet("Paiements")
            if df_paiements.empty:
                st.info("Aucun versement dans le journal pour le moment.")
            else:
                st.dataframe(df_paiements, use_container_width=True, hide_index=True)
                st.download_button(
                    "⬇️ Exporter les paiements (CSV)",
                    data=df_paiements.to_csv(index=False).encode("utf-8-sig"),
                    file_name="historique_paiements.csv", mime="text/csv"
                )
        except Exception as e:
            st.warning(f"Impossible de charger le journal des paiements : {e}")
