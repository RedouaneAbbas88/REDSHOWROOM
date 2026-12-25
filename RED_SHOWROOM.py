import io
from datetime import datetime

import gspread
import pandas as pd
import streamlit as st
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


def generate_receipt_pdf(panier, client_info, receipt_number, invoice_number=None):
    """Génère un reçu PDF séparé pour le montant effectivement versé."""
    pdf = FPDF()
    pdf.add_page()

    total_vente = sum(item["Total TTC"] for item in panier)
    total_verse = sum(item["Payé"] for item in panier)
    reste_a_payer = sum(item["Reste"] for item in panier)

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

    pdf.ln(5)
    pdf.set_font("Arial", size=11)
    pdf.cell(190, 9, f"Montant total de la vente : {total_vente:,.0f} DA", ln=True)
    pdf.set_font("Arial", "B", 13)
    pdf.cell(190, 11, f"MONTANT VERSE : {total_verse:,.0f} DA", border=1, ln=True, align="C")
    pdf.set_font("Arial", size=11)
    pdf.cell(190, 9, f"Reste a payer : {reste_a_payer:,.0f} DA", ln=True)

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


def generate_pdf(panier, client_info, invoice_number=None):
    """Génère une facture ou un bon de vente PDF."""
    pdf = FPDF()
    pdf.add_page()

    pdf.set_font("Arial", "B", 16)
    pdf.cell(190, 10, "NORTH AFRICA ELECTRONICS", ln=True, align="C")

    pdf.ln(5)
    pdf.set_font("Arial", "B", 14)
    title = "FACTURE" if invoice_number else "BON DE VENTE"
    pdf.cell(190, 10, title, ln=True, align="C")

    pdf.set_font("Arial", size=10)
    pdf.cell(190, 8, f"Date : {datetime.now().strftime('%d/%m/%Y')}", ln=True)

    if invoice_number:
        pdf.cell(190, 8, f"Facture N° : {invoice_number}", ln=True)

    pdf.cell(190, 8, f"Client : {client_info['Nom']}", ln=True)
    pdf.cell(190, 8, f"Téléphone : {client_info['Téléphone']}", ln=True)
    if client_info.get("Adresse"):
        pdf.multi_cell(190, 8, f"Adresse : {client_info['Adresse']}")
    if client_info.get("Vendeur"):
        pdf.cell(190, 8, f"Conseiller vendeur : {client_info['Vendeur']}", ln=True)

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

    pdf.set_font("Arial", "B", 10)
    pdf.cell(145, 10, "TOTAL TTC", border=1)
    pdf.cell(45, 10, f"{total_global:,.2f} DA", border=1, ln=True, align="R")

    # FPDF 1.x retourne une chaîne ; FPDF 2.x retourne des octets.
    output = pdf.output(dest="S")
    if isinstance(output, str):
        output = output.encode("latin-1")
    return output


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
                None,  # Toujours produire un BON DE VENTE, pas une facture.
            )

            col_doc1, col_doc2 = st.columns(2)
            with col_doc1:
                st.download_button(
                    "📄 Télécharger le bon de vente",
                    data=bon_vente_pdf,
                    file_name=f"bon_vente_{documents['date_fichier']}.pdf",
                    mime="application/pdf",
                    key="download_sale_document_persistent",
                    use_container_width=True,
                )

            with col_doc2:
                if documents["total_verse"] > 0:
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
                else:
                    st.info(
                        "Aucun bon de versement : aucun montant n'a été payé "
                        "pour cette vente."
                    )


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
