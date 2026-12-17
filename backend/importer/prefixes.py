"""
The prefixes the registry reserves for Carrot's own terms, OMOP concepts, ORCID
iDs and the source vocabularies of Carrot's vocabulary ("V") mappings, and the
namespaces they must point to. An imported file may not bind these names to
other namespaces (see REGISTRY_PREFIXES in steps/full_validate_and_load_checks).

These must match what Carrot Mapper's SSSOM exporter writes
(carrot-mapper: app/airflow/dags/libs/rules_export/sssom.py): keep them in sync.
VOCABULARY_PREFIXES is also seeded into registry_prefix by
registry/migrations/0002_seed_reference_data.py, which keeps its own copy.
"""

# carrot:<field>[/<value>] subjects. The same namespace on every Carrot
# instance, so the same term has the same IRI everywhere.
SUBJECT_PREFIX = "carrot"
SUBJECT_IRI = "https://carrot.ac.uk/registry/terms/"

# OMOP:<concept_id> objects: the concept's page in Athena, OHDSI's vocabulary
# browser, e.g. OMOP:8532 -> https://athena.ohdsi.org/search-terms/terms/8532
OMOP_CONCEPT_PREFIX = "OMOP"
OMOP_CONCEPT_IRI = "https://athena.ohdsi.org/search-terms/terms/"

# creator_id / author_id ORCID iDs, as orcid:<id>.
ORCID_PREFIX = "orcid"
ORCID_IRI = "https://orcid.org/"

# Prefix -> namespace for the subjects of vocabulary ("V") mappings,
# <prefix>:<concept_code>, e.g. ICD10:Z99.1. Namespaces are Bioregistry's
# (https://bioregistry.io), so the same codes published by others merge with
# Carrot's; vocabularies Bioregistry doesn't cover use the Carrot namespace.
VOCABULARY_FALLBACK_IRI = "https://carrot.ac.uk/registry/vocabularies/"
VOCABULARY_PREFIXES = {
    "SNOMED": "http://snomed.info/id/",
    "ICD10": "https://icd.who.int/browse10/2019/en#/",
    "ICD10CM": "https://www.icd10data.com/search?s=",
    "ICD9CM": "http://icd9cm.chrisendres.com/index.php?action=search&srchtext=",
    "LOINC": "https://loinc.org/",
    "RxNorm": "https://mor.nlm.nih.gov/RxNav/search?searchBy=RXCUI&searchTerm=",
    "ATC": "http://www.whocc.no/atc_ddd_index/?code=",
    "MeSH": "http://id.nlm.nih.gov/mesh/",
    "HCPCS": "http://purl.bioontology.org/ontology/HCPCS/",
    "CPT4": "https://www.aapc.com/codes/cpt-codes/",
    "NDC": "http://www.hipaaspace.com/Medical_Billing/Coding/National.Drug.Codes/",
    # Not in Bioregistry: Carrot namespace, reserved so no file can take the names
    "Read": f"{VOCABULARY_FALLBACK_IRI}Read/",
    "OPCS4": f"{VOCABULARY_FALLBACK_IRI}OPCS4/",
    "ICDO3": f"{VOCABULARY_FALLBACK_IRI}ICDO3/",
    "dmd": f"{VOCABULARY_FALLBACK_IRI}dm%2Bd/",
}
