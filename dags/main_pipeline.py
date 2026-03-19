from airflow import DAG
from airflow.operators.python import PythonOperator, BranchPythonOperator
from airflow.operators.empty import EmptyOperator
from datetime import datetime
import requests

# --- 1. FONCTIONS MÉTIER ---

def analyse_ocr_func(**kwargs):
    """
    SIMULATION DE L'OCR
    """
    print("Simulation de l'OCR...")
    
    # Faux document extrait par l'OCR
    faux_document_ocr = {
      "id": "FAC-001",
      "document_type": { "full_match": "FACTURE", "groups": { "1": "FACTURE" } },
      "bloc_signature_coordonnees": {
        "groups": {
          "nom_societe": "MaSuperBoite SAS",
          "siret": "73282932000074"
        }
      },
      "bloc_client": {
        "groups": {
          "societe_client": "MaSuperBoite SAS",
          "siret": "73282932000074"
        }
      },
      "bloc_totaux_tva": {
        "groups": {
          "total_ht": "1 000,00 €",
          "total_ttc": "1 200,00 €"
        }
      }
    }
    
    kwargs['ti'].xcom_push(key="donnees_ocr", value=[faux_document_ocr])
    return "reconnues"


def croisement_donnees_func(**kwargs):
    print("Appel de l'API de Validation...")
    ti = kwargs['ti']
    
    documents_extraits = ti.xcom_pull(key="donnees_ocr", task_ids='analyse_ocr')
    
    dag_run_conf = kwargs.get('dag_run').conf or {}
    siret_attendu = dag_run_conf.get("siret_principal", "73282932000074")
    nom_attendu = dag_run_conf.get("nom_principal", "MaSuperBoite SAS")

    payload = {
        "contexte_utilisateur": {
            "entreprise_id": "ENT-TEST",
            "nom_principal": nom_attendu,
            "siret_principal": siret_attendu
        },
        "documents": documents_extraits
    }

    try:
        response = requests.post("http://data_validation:5030/api/v1/documents/batch", json=payload)
        response.raise_for_status() 
        
        resultat = response.json()
        print(f"Réponse de l'API : {resultat}")

        if resultat.get("anomalies_detectees", 0) == 0:
            return "conforme"
        else:
            ti.xcom_push(key="details_alertes", value=resultat.get("details_alertes"))
            return "incoherentes"
            
    except Exception as e:
        print(f"Erreur de connexion à l'API Flask : {e}")
        return "incoherentes"


def check_conformite(**kwargs):
    statut_conformite = kwargs['ti'].xcom_pull(task_ids='croisement_donnees')
    if statut_conformite == "conforme":
        return 'enregistrement_db_conforme'
    else:
        return 'alerte_donnees_incoherentes'


def mise_a_jour_statut_func(**kwargs):
    """
    SIMULATION DE LA NOTIFICATION AU BACK-END
    """
    ti = kwargs['ti']
    statut_conformite = ti.xcom_pull(task_ids='croisement_donnees')
    
    statut_final = "VALIDE" if statut_conformite == "conforme" else "EN_ATTENTE_SUPERVISION"
    alertes = ti.xcom_pull(key="details_alertes", task_ids='croisement_donnees') if statut_conformite == "incoherentes" else None

    print(f"\n{'='*50}")
    print(f"SIMULATION TERMINEE : STATUT FINAL = {statut_final}")
    print(f"Alertes détectées : {alertes}")
    print(f"Le jour J, on enverra ce résultat via API au Back-end")
    print(f"{'='*50}\n")
    
    return "succes"


# --- 2. DÉFINITION DU DAG ---

with DAG(
    dag_id='hackathon_flow_complet',
    start_date=datetime(2024, 1, 1),
    schedule_interval=None,
    catchup=False,
    tags=['hackathon', 'production']
) as dag:
    
    # Déclaration des tâches
    t_analyse_ocr = PythonOperator(task_id='analyse_ocr', python_callable=analyse_ocr_func)
    t_croisement = PythonOperator(task_id='croisement_donnees', python_callable=croisement_donnees_func)
    
    t_alerte_incoherentes = EmptyOperator(task_id='alerte_donnees_incoherentes')
    t_enregistrement_conforme = EmptyOperator(task_id='enregistrement_db_conforme')
    
    t_maj_statut_fin = PythonOperator(
        task_id='mise_a_jour_statut_bdd', 
        python_callable=mise_a_jour_statut_func,
        trigger_rule='none_failed_min_one_success'
    )
    
    t_fin = EmptyOperator(task_id='fin')

    # Aiguillages
    b_check_conformite = BranchPythonOperator(task_id='donnees_conformes', python_callable=check_conformite)

    # Câblage
    t_analyse_ocr >> t_croisement >> b_check_conformite
    
    b_check_conformite >> t_enregistrement_conforme >> t_maj_statut_fin
    b_check_conformite >> t_alerte_incoherentes >> t_maj_statut_fin
    
    t_maj_statut_fin >> t_fin