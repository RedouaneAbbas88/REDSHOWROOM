import io
import html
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
st.title("📊 Gestion Showroom")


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
@st.cache_data(ttl=10)
def load_sheet(sheet_name):
    """Charge une feuille Google Sheets et retourne un DataFrame."""
    try:
        worksheet = spreadsheet.worksheet(sheet_name)
        data = worksheet.get_all_records()
        return pd.DataFrame(data)
    except Exception as e:
        st.warning(f"Impossible de charger la feuille « {sheet_name} » : {e}")
        return pd.DataFrame()


def append_row(sheet_name, row):
    """Ajoute une ligne dans une feuille et vide le cache."""
    spreadsheet.worksheet(sheet_name).append_row(row, value_input_option="USER_ENTERED")
    load_sheet.clear()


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


def _pdf_export(pdf):
    data = pdf.output(dest="S")
    return data.encode("latin-1") if isinstance(data, str) else data


def _pdf_document_header(pdf, title, reference, date_text):
    pdf.set_fill_color(24, 48, 76)
    pdf.rect(0, 0, 210, 38, "F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_xy(12, 8)
    pdf.set_font("Arial", "B", 17)
    pdf.cell(186, 9, "NORTH AFRICA ELECTRONICS", align="C", ln=True)
    pdf.set_font("Arial", "", 9)
    pdf.cell(186, 6, "SHOWROOM  |  DOCUMENT COMMERCIAL", align="C", ln=True)
    pdf.set_text_color(24, 48, 76)
    pdf.ln(8)
    pdf.set_font("Arial", "B", 16)
    pdf.cell(186, 10, title, align="C", ln=True)
    pdf.set_font("Arial", "", 9)
    pdf.set_text_color(90, 100, 110)
    pdf.cell(186, 7, f"Référence : {reference}    |    Date : {date_text}", align="C", ln=True)
    pdf.ln(7)


def _pdf_client_details(pdf, client):
    pdf.set_fill_color(24, 48, 76)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Arial", "B", 10)
    pdf.cell(186, 9, "  INFORMATIONS CLIENT", border=1, fill=True, ln=True)
    pdf.set_fill_color(244, 247, 250)
    pdf.set_text_color(45, 55, 65)
    pdf.set_font("Arial", "", 9)
    pdf.cell(93, 8, f"  Client : {str(client.get('Nom',''))[:42]}", border="LR", fill=True)
    pdf.cell(93, 8, f"Téléphone : {str(client.get('Téléphone',''))[:25]}", border="R", fill=True, ln=True)
    pdf.cell(186, 8, f"  Adresse : {str(client.get('Adresse',''))[:100]}", border="LR", fill=True, ln=True)
    pdf.cell(186, 8, f"  Conseiller vendeur : {str(client.get('Vendeur',''))[:80]}", border="LBR", fill=True, ln=True)
    pdf.ln(8)


def _pdf_signature_area(pdf):
    pdf.ln(18)
    pdf.set_font("Arial", "B", 9)
    pdf.set_text_color(65, 75, 85)
    pdf.cell(93, 8, "Signature du client", align="C")
    pdf.cell(93, 8, "Cachet et signature", align="C", ln=True)
    y=pdf.get_y()+20
    pdf.line(25,y,90,y)
    pdf.line(120,y,185,y)


def generate_pdf(panier, client_info, invoice_number=None, date_text=None):
    """Génère un bon de vente PDF A4 avec une présentation professionnelle."""
    pdf=FPDF()
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()
    date_text=date_text or datetime.now().strftime("%d/%m/%Y à %H:%M")
    reference=invoice_number or ("BV-"+datetime.now().strftime("%Y%m%d-%H%M%S"))
    _pdf_document_header(pdf,"BON DE VENTE",reference,date_text)
    _pdf_client_details(pdf,client_info)

    pdf.set_fill_color(24,48,76)
    pdf.set_text_color(255,255,255)
    pdf.set_font("Arial","B",9)
    pdf.cell(82,10,"DÉSIGNATION",border=1,fill=True)
    pdf.cell(20,10,"QTÉ",border=1,fill=True,align="C")
    pdf.cell(42,10,"PRIX UNIT. TTC",border=1,fill=True,align="C")
    pdf.cell(42,10,"TOTAL TTC",border=1,fill=True,align="C",ln=True)

    total=0
    pdf.set_font("Arial","",9)
    pdf.set_text_color(45,55,65)
    for i,item in enumerate(panier):
        q=int(item["Quantité"])
        line=float(item["Total TTC"])
        unit=line/q if q else 0
        total+=line
        pdf.set_fill_color(246,248,250) if i%2==0 else pdf.set_fill_color(255,255,255)
        pdf.cell(82,10,str(item["Produit"])[:43],border=1,fill=True)
        pdf.cell(20,10,str(q),border=1,fill=True,align="C")
        pdf.cell(42,10,f"{unit:,.2f} DA",border=1,fill=True,align="R")
        pdf.cell(42,10,f"{line:,.0f} DA",border=1,fill=True,align="R",ln=True)

    pdf.set_fill_color(232,238,244)
    pdf.set_text_color(24,48,76)
    pdf.set_font("Arial","B",10)
    pdf.cell(144,11,"TOTAL TTC",border=1,fill=True)
    pdf.cell(42,11,f"{total:,.0f} DA",border=1,fill=True,align="R",ln=True)
    paid=sum(float(x["Payé"]) for x in panier)
    remaining=sum(float(x["Reste"]) for x in panier)
    pdf.ln(4)
    pdf.set_font("Arial","",10)
    pdf.cell(93,8,f"Montant versé : {paid:,.0f} DA")
    pdf.cell(93,8,f"Reste à payer : {remaining:,.0f} DA",ln=True)
    _pdf_signature_area(pdf)
    pdf.set_y(-17)
    pdf.set_font("Arial","I",8)
    pdf.set_text_color(125,135,145)
    pdf.cell(186,6,"NORTH AFRICA ELECTRONICS — Merci pour votre confiance.",align="C")
    return _pdf_export(pdf)


def generate_receipt_pdf(panier, client_info, receipt_number, invoice_number=None, date_text=None):
    """Génère un bon de versement PDF A4 avec une présentation professionnelle."""
    pdf=FPDF()
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()
    date_text=date_text or datetime.now().strftime("%d/%m/%Y à %H:%M")
    _pdf_document_header(pdf,"BON DE VERSEMENT",receipt_number,date_text)
    _pdf_client_details(pdf,client_info)

    total=sum(float(x["Total TTC"]) for x in panier)
    paid=sum(float(x["Payé"]) for x in panier)
    remaining=sum(float(x["Reste"]) for x in panier)
    if invoice_number:
        pdf.set_font("Arial","",10)
        pdf.set_text_color(60,70,80)
        pdf.cell(186,8,f"Référence de la vente : {invoice_number}",ln=True)
    pdf.set_fill_color(24,48,76)
    pdf.set_text_color(255,255,255)
    pdf.set_font("Arial","B",10)
    pdf.cell(186,9,"  DÉTAIL DU VERSEMENT",border=1,fill=True,ln=True)
    pdf.set_fill_color(244,247,250)
    pdf.set_text_color(45,55,65)
    pdf.set_font("Arial","",10)
    pdf.cell(93,10,"  Montant total de la vente",border=1,fill=True)
    pdf.cell(93,10,f"{total:,.0f} DA",border=1,fill=True,align="R",ln=True)
    pdf.set_fill_color(232,238,244)
    pdf.set_text_color(24,48,76)
    pdf.set_font("Arial","B",14)
    pdf.cell(93,13,"  MONTANT VERSÉ",border=1,fill=True)
    pdf.cell(93,13,f"{paid:,.0f} DA",border=1,fill=True,align="R",ln=True)
    pdf.set_fill_color(255,255,255)
    pdf.set_font("Arial","B",11)
    pdf.cell(93,10,"  Solde restant à payer",border=1,fill=True)
    pdf.cell(93,10,f"{remaining:,.0f} DA",border=1,fill=True,align="R",ln=True)
    _pdf_signature_area(pdf)
    pdf.set_y(-17)
    pdf.set_font("Arial","I",8)
    pdf.set_text_color(125,135,145)
    pdf.cell(186,6,"Reçu établi pour servir de justificatif de versement.",align="C")
    return _pdf_export(pdf)


def _print_shell(title, reference, date_text, client, body):
    esc = lambda v: html.escape(str(v if v is not None else ""))
    return f'''<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
*{{box-sizing:border-box}} body{{margin:0;background:#eef1f5;color:#263445;font-family:Arial,sans-serif}}
.toolbar{{max-width:850px;margin:16px auto;text-align:right}} .print-btn{{background:#18304c;color:white;border:0;border-radius:7px;padding:12px 20px;font-weight:bold;font-size:14px;cursor:pointer}}
.page{{width:210mm;min-height:297mm;margin:0 auto 24px;padding:18mm 16mm;background:white;box-shadow:0 2px 16px #0002}}
.brand{{background:#18304c;color:white;text-align:center;padding:22px 16px;margin:-18mm -16mm 22px}} .brand h1{{margin:0 0 5px;font-size:22px;letter-spacing:.5px}} .brand p{{margin:0;font-size:10px;letter-spacing:2px}}
h2{{text-align:center;color:#18304c;font-size:23px;margin:20px 0 8px}} .ref{{text-align:center;color:#687789;font-size:12px;margin-bottom:22px}}
.section{{background:#18304c;color:white;padding:10px 12px;font-size:12px;font-weight:bold}}
.client{{display:grid;grid-template-columns:1fr 1fr;border:1px solid #dce3eb;margin-bottom:22px}} .client div{{padding:10px 12px;border-bottom:1px solid #e5eaf0;font-size:12px;overflow-wrap:anywhere}} .wide{{grid-column:1/-1}}
.label{{color:#748195;font-size:10px;text-transform:uppercase;display:block;margin-bottom:4px}}
table{{width:100%;border-collapse:collapse;font-size:11px}} th{{background:#e8eef4;color:#18304c;text-align:left;padding:11px 9px}} td{{border-bottom:1px solid #e5eaf0;padding:11px 9px}} .num{{text-align:right;white-space:nowrap}}
.total{{margin:14px 0 0 auto;width:58%}} .total td{{border:0;padding:8px 10px}} .grand td{{background:#18304c;color:white;font-weight:bold;font-size:15px}}
.payment{{border:1px solid #dce3eb;margin-top:18px}} .payrow{{display:flex;justify-content:space-between;padding:14px;border-bottom:1px solid #e5eaf0}} .amount{{background:#edf2f7;color:#18304c;font-weight:bold;font-size:18px}}
.signatures{{display:grid;grid-template-columns:1fr 1fr;gap:35px;margin-top:75px;text-align:center;font-size:11px}} .signatures div{{border-top:1px solid #9aa6b2;padding-top:9px}}
.footer{{margin-top:45px;text-align:center;color:#8793a1;font-size:10px}}
@page{{size:A4;margin:0}} @media print{{body{{background:white}}.toolbar{{display:none!important}}.page{{margin:0;box-shadow:none;width:210mm;min-height:297mm}}}}
@media(max-width:850px){{.page{{width:100%;min-height:auto;padding:24px}}.brand{{margin:-24px -24px 20px}}.toolbar{{padding:0 12px}}}}
</style></head><body><div class="toolbar"><button class="print-btn" onclick="window.print()">🖨️ Imprimer ce document</button></div>
<main class="page"><header class="brand"><h1>NORTH AFRICA ELECTRONICS</h1><p>SHOWROOM · DOCUMENT COMMERCIAL</p></header>
<h2>{esc(title)}</h2><div class="ref">Référence : {esc(reference)} &nbsp; | &nbsp; Date : {esc(date_text)}</div>
<div class="section">INFORMATIONS CLIENT</div><section class="client">
<div><span class="label">Nom du client</span><strong>{esc(client.get('Nom',''))}</strong></div>
<div><span class="label">Téléphone</span><strong>{esc(client.get('Téléphone',''))}</strong></div>
<div class="wide"><span class="label">Adresse</span><strong>{esc(client.get('Adresse',''))}</strong></div>
<div class="wide"><span class="label">Conseiller vendeur</span><strong>{esc(client.get('Vendeur',''))}</strong></div></section>
{body}<footer class="footer">NORTH AFRICA ELECTRONICS — Merci pour votre confiance.</footer></main></body></html>'''


def generate_sale_print_html(panier, client, reference, date_text):
    rows=[]; total=0
    for item in panier:
        q=int(item["Quantité"]); line=float(item["Total TTC"]); unit=line/q if q else 0; total+=line
        rows.append(f"<tr><td>{html.escape(str(item['Produit']))}</td><td class='num'>{q}</td><td class='num'>{unit:,.2f} DA</td><td class='num'>{line:,.0f} DA</td></tr>")
    paid=sum(float(x["Payé"]) for x in panier); rest=sum(float(x["Reste"]) for x in panier)
    body=f'''<table><thead><tr><th>Produit</th><th class="num">Qté</th><th class="num">Prix unitaire TTC</th><th class="num">Total TTC</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
<table class="total"><tr class="grand"><td>TOTAL TTC</td><td class="num">{total:,.0f} DA</td></tr><tr><td>Montant versé</td><td class="num">{paid:,.0f} DA</td></tr><tr><td>Reste à payer</td><td class="num">{rest:,.0f} DA</td></tr></table>
<div class="signatures"><div>Signature du client</div><div>Cachet et signature</div></div>'''
    return _print_shell("BON DE VENTE",reference,date_text,client,body)


def generate_receipt_print_html(panier, client, reference, sale_reference, date_text):
    total=sum(float(x["Total TTC"]) for x in panier); paid=sum(float(x["Payé"]) for x in panier); rest=sum(float(x["Reste"]) for x in panier)
    body=f'''<div class="payment"><div class="section">DÉTAIL DU VERSEMENT</div>
<div class="payrow"><span>Référence de la vente</span><strong>{html.escape(str(sale_reference or '—'))}</strong></div>
<div class="payrow"><span>Montant total de la vente</span><strong>{total:,.0f} DA</strong></div>
<div class="payrow amount"><span>MONTANT VERSÉ</span><span>{paid:,.0f} DA</span></div>
<div class="payrow"><span>Solde restant à payer</span><strong>{rest:,.0f} DA</strong></div></div>
<div class="signatures"><div>Signature du client</div><div>Cachet et signature</div></div>'''
    return _print_shell("BON DE VERSEMENT",reference,date_text,client,body)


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

if "charges_panier" not in st.session_state:
    st.session_state.charges_panier = []

# Dernière vente enregistrée : les documents restent accessibles après les reruns
# Streamlit (clic sur télécharger, changement de widget, etc.) dans la même session.
if "derniere_vente_documents" not in st.session_state:
    st.session_state.derniere_vente_documents = None

if "show_sale_preview" not in st.session_state:
    st.session_state.show_sale_preview = False
if "show_receipt_preview" not in st.session_state:
    st.session_state.show_receipt_preview = False


# =====================================================
# NAVIGATION
# =====================================================
tabs = [
    "🛒 Ajouter Stock",
    "💰 Enregistrer Vente",
    "📦 État Stock",
    "📄 Historique Ventes",
    "💳 Paiements partiels",
    "🧾 Charges quotidiennes",
]

tab_choice = st.radio("Choisir un onglet", tabs, horizontal=True)


# =====================================================
# ONGLET 1 — AJOUT STOCK
# =====================================================
if tab_choice == "🛒 Ajouter Stock":
    st.header("Ajouter du stock")

    if produits_dispo:
        with st.form("form_stock"):
            produit = st.selectbox("Produit *", produits_dispo)

            prix_achat = 0.0
            if (
                not df_produits.empty
                and "Prix unitaire" in df_produits.columns
            ):
                lignes = df_produits.loc[df_produits["Produit"].astype(str) == produit]
                if not lignes.empty:
                    prix_achat = to_number(lignes.iloc[0]["Prix unitaire"])

            st.number_input(
                "Prix d'achat unitaire (DA)",
                min_value=0.0,
                value=float(prix_achat),
                step=100.0,
                disabled=True,
            )
            quantite = st.number_input("Quantité achetée", min_value=1, step=1)
            submit_stock = st.form_submit_button("Ajouter au stock")

        if submit_stock:
            try:
                row = [
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    produit,
                    int(quantite),
                    float(prix_achat),
                ]
                append_row("Stock", row)
                st.success("Stock ajouté avec succès.")
            except Exception as e:
                st.error(f"Erreur lors de l'ajout du stock : {e}")


# =====================================================
# ONGLET 2 — ENREGISTRER UNE VENTE
# =====================================================
elif tab_choice == "💰 Enregistrer Vente":
    st.header("Enregistrer une vente")

    if produits_dispo:
        st.subheader("Produit vendu")

        col1, col2 = st.columns(2)
        with col1:
            produit = st.selectbox("Produit vendu *", produits_dispo)
            quantite = st.number_input("Quantité *", min_value=1, step=1)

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
            vendeur = st.selectbox("Conseiller vendeur *", vendeurs_disponibles)
        else:
            vendeur = st.text_input(
                "Nom du vendeur / conseiller *",
                placeholder="Saisir le nom du conseiller",
                help="Pour obtenir une liste déroulante, crée une feuille Google Sheets « Vendeurs » avec une colonne « Vendeur »."
            )

        st.divider()
        st.subheader("Informations client")

        client_nom = st.text_input("Nom du client *")
        client_tel = st.text_input("Contact téléphone *")
        client_adresse = st.text_input("Adresse *")

        montant_paye = st.number_input(
            "Montant payé pour ce produit (DA)",
            min_value=0,
            max_value=int(total_ttc),
            value=int(total_ttc),
            step=1,
        )

        reste = int(total_ttc) - int(montant_paye)
        st.warning(f"Reste à payer : {reste:,.0f} DA")

        if st.button("➕ Ajouter au panier"):
            if (
                not vendeur.strip()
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
                        "Payé": int(montant_paye),
                        "Reste": int(reste),
                        "Nom": client_nom.strip(),
                        "Téléphone": client_tel.strip(),
                        "Adresse": client_adresse.strip(),
                        "Vendeur": vendeur.strip(),
                    }
                )
                st.success("Produit ajouté au panier.")

        if st.session_state.panier:
            st.divider()
            st.subheader("🧺 Panier")

            df_panier = pd.DataFrame(st.session_state.panier)
            st.dataframe(df_panier, use_container_width=True, hide_index=True)

            total_panier = sum(item["Total TTC"] for item in st.session_state.panier)
            paye_panier = sum(item["Payé"] for item in st.session_state.panier)
            reste_panier = sum(item["Reste"] for item in st.session_state.panier)

            col1, col2, col3 = st.columns(3)
            col1.metric("Total TTC", f"{total_panier:,.0f} DA")
            col2.metric("Total payé", f"{paye_panier:,.0f} DA")
            col3.metric("Reste à payer", f"{reste_panier:,.0f} DA")

            col_validate, col_clear = st.columns(2)

            with col_validate:
                valider_vente = st.button("✅ Enregistrer la vente", type="primary")

            with col_clear:
                annuler_panier = st.button("🗑️ Vider le panier")

            if annuler_panier:
                st.session_state.panier = []
                st.rerun()

            if valider_vente:
                try:
                    df_ventes = load_sheet("Ventes")

                    dernier = 0
                    if (
                        not df_ventes.empty
                        and "Numéro de facture" in df_ventes.columns
                    ):
                        factures = (
                            df_ventes["Numéro de facture"]
                            .dropna()
                            .astype(str)
                        )
                        nums = factures.str.split("/").str[0]
                        nums = pd.to_numeric(nums, errors="coerce").dropna()
                        if not nums.empty:
                            dernier = int(nums.max())

                    prochain_num = f"{dernier + 1:03d}/{datetime.now().year}"

                    for item in st.session_state.panier:
                        row = [
                            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            item["Nom"],
                            "",  # Ancienne colonne Email conservée pour respecter la structure Google Sheets
                            item["Téléphone"],
                            "",  # Ancienne colonne RC
                            "",  # Ancienne colonne NIF
                            "",  # Ancienne colonne ART
                            item["Adresse"],
                            item["Produit"],
                            item["Quantité"],
                            item["Prix"],
                            item["Total TTC"],
                            item["Payé"],
                            item["Reste"],
                            prochain_num,
                            item["Vendeur"],
                        ]
                        append_row("Ventes", row)

                    # Sauvegarder une copie de la vente en session pour pouvoir
                    # télécharger les deux documents séparément, sans ressaisir.
                    panier_enregistre = [dict(item) for item in st.session_state.panier]
                    client_info = dict(panier_enregistre[0])
                    total_verse = sum(item["Payé"] for item in panier_enregistre)

                    numero_recu = generate_reference("VER") if total_verse > 0 else None
                    date_vente = datetime.now().strftime("%Y%m%d-%H%M%S")
                    date_vente_affichage = datetime.now().strftime("%d/%m/%Y à %H:%M")
                    st.session_state.show_sale_preview = False
                    st.session_state.show_receipt_preview = False

                    st.session_state.derniere_vente_documents = {
                        "panier": panier_enregistre,
                        "client": client_info,
                        "numero_facture": prochain_num,
                        "numero_recu": numero_recu,
                        "date_fichier": date_vente,
                        "date_affichage": date_vente_affichage,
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

        # Documents disponibles après l'enregistrement de la vente.
        documents = st.session_state.derniere_vente_documents
        if documents:
            st.divider()
            st.subheader("📄 Documents de la dernière vente")
            st.caption("Imprime ou télécharge chaque document sans refaire la saisie ni enregistrer une deuxième fois.")
            date_doc = documents.get("date_affichage", datetime.now().strftime("%d/%m/%Y à %H:%M"))
            ref_vente = documents.get("numero_facture") or f"BV-{documents['date_fichier']}"

            bon_vente_pdf = generate_pdf(documents["panier"], documents["client"], ref_vente, date_text=date_doc)
            bon_vente_html = generate_sale_print_html(documents["panier"], documents["client"], ref_vente, date_doc)

            st.markdown("#### 📄 Bon de vente")
            c1, c2 = st.columns(2)
            with c1:
                st.download_button("⬇️ Télécharger le bon de vente (PDF)", data=bon_vente_pdf,
                    file_name=f"bon_vente_{documents['date_fichier']}.pdf", mime="application/pdf",
                    key="download_sale_document_persistent", use_container_width=True)
            with c2:
                if st.button("🖨️ Imprimer le bon de vente", key="show_print_sale", use_container_width=True):
                    st.session_state.show_sale_preview = True
            if st.session_state.show_sale_preview:
                with st.expander("Aperçu du bon de vente", expanded=True):
                    components.html(bon_vente_html, height=1050, scrolling=True)

            st.divider()
            st.markdown("#### 🧾 Bon de versement")
            if documents["total_verse"] > 0:
                recu_pdf = generate_receipt_pdf(documents["panier"], documents["client"],
                    documents["numero_recu"], documents["numero_facture"] or None, date_text=date_doc)
                recu_html = generate_receipt_print_html(documents["panier"], documents["client"],
                    documents["numero_recu"], documents["numero_facture"] or None, date_doc)
                c3, c4 = st.columns(2)
                with c3:
                    st.download_button("⬇️ Télécharger le bon de versement (PDF)", data=recu_pdf,
                        file_name=f"bon_versement_{documents['numero_recu']}.pdf", mime="application/pdf",
                        key="download_payment_receipt_persistent", use_container_width=True)
                with c4:
                    if st.button("🖨️ Imprimer le bon de versement", key="show_print_receipt", use_container_width=True):
                        st.session_state.show_receipt_preview = True
                if st.session_state.show_receipt_preview:
                    with st.expander("Aperçu du bon de versement", expanded=True):
                        components.html(recu_html, height=850, scrolling=True)
            else:
                st.info("Aucun bon de versement : aucun montant n'a été payé pour cette vente.")



# =====================================================
# ONGLET 3 — ÉTAT DU STOCK
# =====================================================
elif tab_choice == "📦 État Stock":
    st.header("Stock restant")

    df_stock = load_sheet("Stock")
    df_ventes = load_sheet("Ventes")

    if df_stock.empty:
        st.info("Aucun mouvement de stock enregistré.")
    elif "Produit" not in df_stock.columns or "Quantité" not in df_stock.columns:
        st.error("La feuille « Stock » doit contenir les colonnes « Produit » et « Quantité ».")
    else:
        stock = df_stock.copy()
        stock["Quantité"] = pd.to_numeric(stock["Quantité"], errors="coerce").fillna(0)
        stock = stock.groupby("Produit", as_index=False)["Quantité"].sum()

        if (
            not df_ventes.empty
            and "Produit" in df_ventes.columns
            and "Quantité" in df_ventes.columns
        ):
            ventes = df_ventes.copy()
            ventes["Quantité"] = pd.to_numeric(
                ventes["Quantité"], errors="coerce"
            ).fillna(0)
            ventes = ventes.groupby("Produit", as_index=False)["Quantité"].sum()
            stock = stock.merge(
                ventes,
                on="Produit",
                how="left",
                suffixes=("_acheté", "_vendu"),
            )
            stock["Quantité_vendu"] = stock["Quantité_vendu"].fillna(0)
            stock["Stock restant"] = (
                stock["Quantité_acheté"] - stock["Quantité_vendu"]
            )
            resultat = stock[["Produit", "Quantité_acheté", "Quantité_vendu", "Stock restant"]]
        else:
            stock["Stock restant"] = stock["Quantité"]
            resultat = stock[["Produit", "Quantité", "Stock restant"]]

        st.dataframe(resultat, use_container_width=True, hide_index=True)


# =====================================================
# ONGLET 4 — HISTORIQUE DES VENTES
# =====================================================
elif tab_choice == "📄 Historique Ventes":
    st.header("Historique des ventes")

    df = load_sheet("Ventes")
    if df.empty:
        st.info("Aucune vente enregistrée.")
    else:
        st.dataframe(df, use_container_width=True, hide_index=True)
        st.download_button(
            "⬇️ Exporter l'historique en CSV",
            data=df.to_csv(index=False).encode("utf-8-sig"),
            file_name="historique_ventes.csv",
            mime="text/csv",
        )


# =====================================================
# ONGLET 5 — PAIEMENTS PARTIELS
# =====================================================
elif tab_choice == "💳 Paiements partiels":
    st.header("Suivi des paiements partiels")

    df = load_sheet("Ventes")
    if df.empty:
        st.info("Aucune vente enregistrée.")
    elif "Reste" not in df.columns:
        st.error("La feuille « Ventes » ne contient pas la colonne « Reste ».")
    else:
        df["Reste"] = pd.to_numeric(df["Reste"], errors="coerce").fillna(0)
        partiels = df[df["Reste"] > 0]

        if partiels.empty:
            st.success("Aucun paiement en attente.")
        else:
            st.metric("Total restant à encaisser", f"{partiels['Reste'].sum():,.0f} DA")
            st.dataframe(partiels, use_container_width=True, hide_index=True)


# =====================================================
# ONGLET 6 — CHARGES QUOTIDIENNES
# =====================================================
elif tab_choice == "🧾 Charges quotidiennes":
    st.header("Note de charges")

    ref = generate_reference()
    st.info(f"Référence : {ref}")

    with st.form("form_charge"):
        date_charge = st.date_input("Date", value=datetime.today().date())
        type_charge = st.text_input("Type de charge *")
        description = st.text_input("Description *")
        fournisseur = st.text_input("Fournisseur")
        montant = st.number_input("Montant (DA) *", min_value=0, step=100)
        submit_charge = st.form_submit_button("Ajouter au panier")

    if submit_charge:
        if not description.strip() or montant <= 0:
            st.error("La description et un montant supérieur à zéro sont obligatoires.")
        else:
            st.session_state.charges_panier.append(
                [
                    ref,
                    str(date_charge),
                    type_charge.strip(),
                    description.strip(),
                    fournisseur.strip(),
                    int(montant),
                ]
            )
            st.success("Charge ajoutée au panier.")

    if st.session_state.charges_panier:
        df_charges = pd.DataFrame(
            st.session_state.charges_panier,
            columns=[
                "Référence",
                "Date",
                "Type",
                "Description",
                "Fournisseur",
                "Montant",
            ],
        )

        st.subheader("Charges en attente")
        st.dataframe(df_charges, use_container_width=True, hide_index=True)
        st.metric("Total des charges", f"{df_charges['Montant'].sum():,.0f} DA")

        col1, col2 = st.columns(2)
        with col1:
            valider_charges = st.button("✅ Valider les charges", type="primary")
        with col2:
            vider_charges = st.button("🗑️ Vider le panier des charges")

        if vider_charges:
            st.session_state.charges_panier = []
            st.rerun()

        if valider_charges:
            try:
                for row in st.session_state.charges_panier:
                    append_row("Charges", row)

                st.session_state.charges_panier = []
                st.success("Charges enregistrées avec succès.")
                st.rerun()
            except Exception as e:
                st.error(f"Erreur lors de l'enregistrement des charges : {e}")
