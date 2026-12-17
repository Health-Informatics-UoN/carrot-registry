"""
The registry's reference data: origins, statuses, predicates, justifications,
licences and reserved prefixes. Combines Mapper's registry migrations 0002,
0007, 0010 and 0011 (carrot-mapper@245a4369); every step is idempotent, so it
is safe on a database that already holds data copied from Mapper.
"""

from django.db import migrations

ORIGINS = [
    (
        "CARROT_DIRECT_PUBLISH",
        "Carrot direct publish",
        "Published directly from a Carrot Mapper scan report.",
    ),
    ("SSSOM_UPLOAD", "SSSOM upload", "Imported from an uploaded SSSOM file."),
]

STATUSES = [
    ("DRAFT", "Draft", "Not yet publicly visible."),
    ("PUBLISHED", "Published", "Publicly visible, searchable and downloadable."),
    ("WITHDRAWN", "Withdrawn", "Previously published, no longer recommended for use."),
]

# (predicate_id, label, description, is_recommended)
PREDICATES = [
    (
        "skos:exactMatch",
        "exact match",
        "The subject and object can be used interchangeably.",
        True,
    ),
    (
        "skos:closeMatch",
        "close match",
        "The subject and object are similar enough to be used interchangeably in some contexts.",
        True,
    ),
    ("skos:broadMatch", "broad match", "The object is broader than the subject.", True),
    (
        "skos:narrowMatch",
        "narrow match",
        "The object is narrower than the subject.",
        True,
    ),
    (
        "skos:relatedMatch",
        "related match",
        "The subject and object are associated in some unspecified way.",
        True,
    ),
    (
        "owl:equivalentClass",
        "equivalent class",
        "The subject and object classes are logically equivalent.",
        False,
    ),
    (
        "owl:sameAs",
        "same as",
        "The subject and object individuals are the same.",
        False,
    ),
    (
        "rdfs:subClassOf",
        "subclass of",
        "The subject class is a subclass of the object class.",
        False,
    ),
    (
        "oboInOwl:hasDbXref",
        "has database cross reference",
        "Weak cross-reference between subject and object.",
        False,
    ),
]

JUSTIFICATIONS = [
    (
        "semapv:ManualMappingCuration",
        "manual mapping curation",
        "Mapping established by a human curator.",
    ),
    (
        "semapv:LexicalMatching",
        "lexical matching",
        "Mapping established by comparing lexical features such as labels.",
    ),
    (
        "semapv:LexicalSimilarityThresholdMatching",
        "lexical similarity threshold matching",
        "Mapping established when lexical similarity exceeds a threshold.",
    ),
    (
        "semapv:SemanticSimilarityThresholdMatching",
        "semantic similarity threshold matching",
        "Mapping established when semantic similarity exceeds a threshold.",
    ),
    (
        "semapv:LogicalReasoning",
        "logical reasoning",
        "Mapping inferred by a logical reasoner.",
    ),
    (
        "semapv:CompositeMatching",
        "composite matching",
        "Mapping established using a combination of approaches.",
    ),
    (
        "semapv:MappingChaining",
        "mapping chaining",
        "Mapping inferred by chaining other mappings.",
    ),
    (
        "semapv:MappingReview",
        "mapping review",
        "Mapping reviewed and confirmed by a reviewer.",
    ),
    (
        "semapv:UnspecifiedMatching",
        "unspecified matching",
        "The matching process is unknown or unspecified.",
    ),
]


def seed(apps, schema_editor):
    Origin = apps.get_model("registry", "Origin")
    Status = apps.get_model("registry", "Status")
    Predicate = apps.get_model("registry", "Predicate")
    MappingJustification = apps.get_model("registry", "MappingJustification")

    for id_, label, desc in ORIGINS:
        Origin.objects.update_or_create(
            id=id_, defaults={"label": label, "description": desc}
        )
    for id_, label, desc in STATUSES:
        Status.objects.update_or_create(
            id=id_, defaults={"label": label, "description": desc}
        )
    for pid, label, desc, rec in PREDICATES:
        Predicate.objects.update_or_create(
            predicate_id=pid,
            defaults={"label": label, "description": desc, "is_recommended": rec},
        )
    for jid, label, desc in JUSTIFICATIONS:
        MappingJustification.objects.update_or_create(
            justification_id=jid, defaults={"label": label, "description": desc}
        )


# SSSOM's built-in prefixes and the ones Carrot's own files use (the import's
# REGISTRY_PREFIXES).
RESERVED_PREFIXES = {
    "owl": "http://www.w3.org/2002/07/owl#",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "semapv": "https://w3id.org/semapv/vocab/",
    "skos": "http://www.w3.org/2004/02/skos/core#",
    "sssom": "https://w3id.org/sssom/",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
    "linkml": "https://w3id.org/linkml/",
    "carrot": "https://carrot.ac.uk/registry/terms/",
    "OMOP": "https://athena.ohdsi.org/search-terms/terms/",
    "orcid": "https://orcid.org/",
    "oboInOwl": "http://www.geneontology.org/formats/oboInOwl#",
}


def seed_reserved_prefixes(apps, schema_editor):
    Prefix = apps.get_model("registry", "Prefix")
    names = set(Prefix.objects.values_list("prefix", flat=True))
    namespaces = set(Prefix.objects.values_list("namespace", flat=True))
    Prefix.objects.bulk_create(
        [
            Prefix(prefix=name, namespace=namespace)
            for name, namespace in RESERVED_PREFIXES.items()
            if name not in names and namespace not in namespaces
        ],
        ignore_conflicts=True,
    )


SPDX_LICENSE_IRI = "https://spdx.org/licenses/"

# (SPDX id, SPDX name, other IRIs the licence is known by)
# see_also feeds the Airflow match_license, which resolves the licence IRI in
# an uploaded SSSOM file. It already ignores scheme, "www.", a trailing slash
# and page suffixes such as /legalcode, so one form of each IRI is enough;
# both the deed and the legal code are listed so the common forms match exactly.
OPEN_LICENSES = [
    (
        "CC0-1.0",
        "Creative Commons Zero v1.0 Universal",
        [
            "https://creativecommons.org/publicdomain/zero/1.0/",
            "https://creativecommons.org/publicdomain/zero/1.0/legalcode",
        ],
    ),
    (
        "PDDL-1.0",
        "Open Data Commons Public Domain Dedication & License 1.0",
        [
            "https://opendatacommons.org/licenses/pddl/1.0/",
            "https://opendatacommons.org/licenses/pddl/1-0/",
        ],
    ),
]

OPEN_LICENSE_IDS = [lic[0] for lic in OPEN_LICENSES]


def seed_open_licenses(apps, schema_editor):
    License = apps.get_model("registry", "License")
    MappingSet = apps.get_model("registry", "MappingSet")

    # Clear out the rest first, so no leftover row holds an IRI (unique) that
    # an allowlisted licence is about to take.
    others = License.objects.exclude(id__in=OPEN_LICENSE_IDS)
    # license_id is nullable; a NULL in a NOT IN subquery would match nothing.
    referenced = MappingSet.objects.filter(license_id__isnull=False).values(
        "license_id"
    )
    others.exclude(id__in=referenced).delete()
    others.update(is_deprecated=True)

    for id_, label, see_also in OPEN_LICENSES:
        License.objects.update_or_create(
            id=id_,
            defaults={
                "license_iri": f"{SPDX_LICENSE_IRI}{id_}",
                "spdx_id": id_,
                "label": label,
                "is_open": True,
                "is_deprecated": False,
                "see_also": see_also,
            },
        )


# The prefixes of the subjects of Carrot's vocabulary ("V") mappings
# (<prefix>:<concept_code>, e.g. ICD10:Z99.1), reserved by the import. A copy
# of Mapper's rules exporter VOCABULARY_PREFIXES
# (app/airflow/dags/libs/rules_export/sssom.py) and of importer/prefixes.py:
# keep them in sync.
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
    "Read": f"{VOCABULARY_FALLBACK_IRI}Read/",
    "OPCS4": f"{VOCABULARY_FALLBACK_IRI}OPCS4/",
    "ICDO3": f"{VOCABULARY_FALLBACK_IRI}ICDO3/",
    "dmd": f"{VOCABULARY_FALLBACK_IRI}dm%2Bd/",
}


def seed_vocabulary_prefixes(apps, schema_editor):
    """
    A name or namespace already registered (by an earlier SSSOM upload) is
    skipped: its terms keep their prefix, and the DAG rewrites CURIEs in a
    registered namespace to the registered name.
    """
    Prefix = apps.get_model("registry", "Prefix")
    names = set(Prefix.objects.values_list("prefix", flat=True))
    namespaces = set(Prefix.objects.values_list("namespace", flat=True))
    Prefix.objects.bulk_create(
        [
            Prefix(prefix=name, namespace=namespace)
            for name, namespace in VOCABULARY_PREFIXES.items()
            if name not in names and namespace not in namespaces
        ],
        ignore_conflicts=True,
    )


class Migration(migrations.Migration):
    dependencies = [
        ("registry", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(seed, migrations.RunPython.noop),
        migrations.RunPython(seed_reserved_prefixes, migrations.RunPython.noop),
        migrations.RunPython(seed_open_licenses, migrations.RunPython.noop),
        migrations.RunPython(seed_vocabulary_prefixes, migrations.RunPython.noop),
    ]
