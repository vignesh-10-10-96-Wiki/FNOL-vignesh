import sys
import json
import re
from pypdf import PdfReader
from collections import defaultdict

# --- Utility helpers -------------------------------------------------------
def normalize_name(name: str) -> str:
    """Lowercase, remove punctuation, collapse whitespace for fuzzy matching."""
    if not name:
        return ""
    s = name.lower()
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s

def bool_from_pdf_value(v):
    """Normalize common PDF checkbox values to Python bool or None."""
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    s = str(v).lower()
    if s in ("yes", "on", "/yes", "/on", "true", "1"):
        return True
    if s in ("no", "off", "/no", "/off", "false", "0"):
        return False
    return None

def safe_val(v):
    """Convert empty strings to None, keep other values."""
    if v is None:
        return None
    if isinstance(v, str) and v.strip() == "":
        return None
    return v

# --- Canonical ACORD schema template ---------------------------------------
def acord_template():
    return {
        "form_name": "ACORD Automobile Loss Notice (ACORD 2, 2016/10)",
        "metadata": {
            "date_of_loss": None,
            "agency_contact_name": None,
            "agency_phone": None,
            "agency_fax": None,
            "agency_email": None,
            "code": None,
            "subcode": None,
            "insured_location_code": None,
            "date_of_loss_time": None,
            "am_checked": None,
            "pm_checked": None,
            "carrier": None,
            "naic_code": None,
            "policy_number": None,
            "line_of_business": None,
            "agency_customer_id": None
        },
        "insured": {
            "name": None,
            "mailing_address": None,
            "date_of_birth": None,
            "fein": None,
            "marital_status_or_civil_union": None,
            "primary_phone": {"number": None, "type": None},
            "secondary_phone": {"number": None, "type": None},
            "primary_email": None,
            "secondary_email": None
        },
        "contact_for_claim": {
            "contact_insured_checkbox": None,
            "name": None,
            "mailing_address": None,
            "primary_phone": {"number": None, "type": None},
            "secondary_phone": {"number": None, "type": None},
            "when_to_contact": None,
            "primary_email": None,
            "secondary_email": None
        },
        "loss": {
            "location": {"street": None, "city_state_zip": None, "country": None, "description_if_not_specific_street": None},
            "police_or_fire_contacted": None,
            "report_number": None,
            "description_of_accident": None
        },
        "insured_vehicle": {
            "vehicle_number": None, "year": None, "make": None, "body_type": None,
            "plate_number": None, "plate_state": None, "model": None, "vin": None, "owner_same_as_insured": None
        },
        "owner": {"name_and_address": None, "checked_same_as_insured": None},
        "driver": {
            "name_and_address": None, "checked_same_as_owner": None,
            "primary_phone": {"number": None, "type": None}, "secondary_phone": {"number": None, "type": None},
            "primary_email": None, "secondary_email": None, "relation_to_insured": None,
            "date_of_birth": None, "drivers_license_number": None, "drivers_license_state": None,
            "purpose_of_use": None, "used_with_permission": None
        },
        "damage_and_child_restraint": {
            "describe_damage": None, "child_restraint_installed": None,
            "child_restraint_in_use": None, "child_restraint_sustained_loss": None,
            "estimate_amount": None, "where_can_vehicle_be_seen": None,
            "when_can_vehicle_be_seen": None, "other_insurance_on_vehicle": {"carrier": None, "policy_number": None}
        },
        "other_vehicle_or_property_damaged": [],
        "injured": [],
        "witnesses_or_passengers": [],
        "reported": {"reported_by": None, "reported_to": None},
        "remarks_acord_101": None,
        "state_fraud_notices": [],
        "document_metadata": {"pages": None, "acord_version": "ACORD 2 (2016/10)", "static_text_present": True}
    }

# --- Mapping rules (simple fuzzy mapping) ---------------------------------
# Map normalized field name fragments to schema paths.
# Add or adjust keys to match your PDF's actual field names.
MAPPING = {
    # metadata
    "date of loss": ("metadata", "date_of_loss"),
    "date (mm/dd/yyyy)": ("metadata", "date_of_loss"),
    "agency contact name": ("metadata", "agency_contact_name"),
    "phone (a c no ext)": ("metadata", "agency_phone"),
    "fax (a c no)": ("metadata", "agency_fax"),
    "e mail address": ("metadata", "agency_email"),
    "carrier": ("metadata", "carrier"),
    "naic code": ("metadata", "naic_code"),
    "policy number": ("metadata", "policy_number"),
    "line of business": ("metadata", "line_of_business"),
    "agency customer id": ("metadata", "agency_customer_id"),
    # insured
    "name of insured": ("insured", "name"),
    "insured's mailing address": ("insured", "mailing_address"),
    "date of birth": ("insured", "date_of_birth"),
    "fein": ("insured", "fein"),
    "marital status": ("insured", "marital_status_or_civil_union"),
    "primary phone": ("insured", "primary_phone"),
    "secondary phone": ("insured", "secondary_phone"),
    "primary e mail": ("insured", "primary_email"),
    "secondary e mail": ("insured", "secondary_email"),
    # contact
    "contact insured": ("contact_for_claim", "contact_insured_checkbox"),
    "name of contact": ("contact_for_claim", "name"),
    "contact's mailing address": ("contact_for_claim", "mailing_address"),
    "when to contact": ("contact_for_claim", "when_to_contact"),
    "primary e mail address": ("contact_for_claim", "primary_email"),
    # loss
    "location of loss": ("loss", "location"),
    "police or fire department contacted": ("loss", "police_or_fire_contacted"),
    "report number": ("loss", "report_number"),
    "description of accident": ("loss", "description_of_accident"),
    # vehicle
    "veh #": ("insured_vehicle", "vehicle_number"),
    "year": ("insured_vehicle", "year"),
    "make": ("insured_vehicle", "make"),
    "plate number": ("insured_vehicle", "plate_number"),
    "state": ("insured_vehicle", "plate_state"),
    "model": ("insured_vehicle", "model"),
    "v i n": ("insured_vehicle", "vin"),
    # owner/driver
    "owner's name and address": ("owner", "name_and_address"),
    "driver's name and address": ("driver", "name_and_address"),
    "driver's license number": ("driver", "drivers_license_number"),
    "used with permission": ("driver", "used_with_permission"),
    # damage
    "describe damage": ("damage_and_child_restraint", "describe_damage"),
    "estimate amount": ("damage_and_child_restraint", "estimate_amount"),
    "where can vehicle be seen": ("damage_and_child_restraint", "where_can_vehicle_be_seen"),
    # other
    "reported by": ("reported", "reported_by"),
    "reported to": ("reported", "reported_to"),
    "remarks": ("remarks_acord_101",),
}

# --- Extraction and mapping ------------------------------------------------
def extract_form_fields(pdf_path):
    reader = PdfReader(pdf_path)
    try:
        raw = reader.get_fields() or {}
    except Exception:
        raw = {}
    # pypdf returns dict where keys are field names and values are dicts or values
    extracted = {}
    for fname, finfo in raw.items():
        # field name normalization
        norm = normalize_name(fname)
        # value extraction
        val = None
        if isinstance(finfo, dict):
            # common keys: '/V', 'V', 'value'
            val = finfo.get('/V') or finfo.get('V') or finfo.get('value') or finfo.get('DV') or finfo.get('default')
        else:
            val = finfo
        # convert appearance booleans
        if isinstance(val, str) and val.startswith('/'):
            val = val[1:]
        extracted[fname] = safe_val(val)
    # also capture page count
    pages = len(reader.pages)
    return extracted, pages

def map_to_schema(extracted_fields):
    schema = acord_template()
    # keep track of unmapped fields for debugging
    unmapped = {}
    # precompute normalized mapping keys
    norm_map = {k: v for k, v in MAPPING.items()}
    for raw_name, raw_val in extracted_fields.items():
        n = normalize_name(raw_name)
        mapped = False
        # direct substring match against mapping keys
        for key_fragment, path in norm_map.items():
            if key_fragment in n:
                # assign value into schema at path
                if len(path) == 2:
                    section, field = path
                    # special handling for phone/email nested structures
                    if section in schema and isinstance(schema[section].get(field), dict):
                        # try to split phone type if present in field name
                        if "phone" in field or "primary_phone" in field or "secondary_phone" in field:
                            # put raw_val into number slot
                            schema[section][field]["number"] = raw_val
                        else:
                            schema[section][field] = raw_val
                    else:
                        schema[section][field] = raw_val
                else:
                    # single-level assignment (e.g., remarks)
                    schema[path[0]] = raw_val
                mapped = True
                break
        if not mapped:
            # try some boolean checkbox detection
            if "check" in n or "checkbox" in n or "used with permission" in n or n.endswith("y/n"):
                # attempt boolean conversion
                schema["metadata"].setdefault("extra_checkboxes", {})[raw_name] = bool_from_pdf_value(raw_val)
                mapped = True
            else:
                unmapped[raw_name] = raw_val
    # post-process some known boolean fields by scanning unmapped keys
    for k in list(unmapped.keys()):
        nk = normalize_name(k)
        if "am" == nk or nk.endswith("am"):
            schema["metadata"]["am_checked"] = bool_from_pdf_value(unmapped.pop(k))
        if "pm" == nk or nk.endswith("pm"):
            schema["metadata"]["pm_checked"] = bool_from_pdf_value(unmapped.pop(k))
    return schema, unmapped

# --- Main ------------------------------------------------------------------
def main():
    fnol_data = {}
    temp = {}
    extracted_fields, pages = extract_form_fields("/home/jovyan/work/test.pdf")
    temp['Policy Number'] = extracted_fields['Text7']
    temp[' Policyholder Name'] = extracted_fields['NAME CONTACT']
    temp['Effective Dates'] = extracted_fields['Text1']
    fnol_data['Policy info'] = temp
    temp.clear()
    temp['Date'] = extracted_fields['Text3']
    temp['Time'] = extracted_fields['Text4']
    temp['Location'] = extracted_fields['DESCRIBE LOCATION OF LOSS IF NOT AT SPECIFIC STREET ADDRESS']
    temp['Description'] = extracted_fields['DESCRIPTION OF ACCIDENT ACORD 101 Additional Remarks Schedule may be attached if more space is required']
    fnol_data['Incident info'] = temp
    temp.clear()
    temp['Asset type'] = extracted_fields['TYPE BODY']
    temp['Asset id'] = extracted_fields['PLATE NUMBER']
    temp['Estimated damage'] = extracted_fields['Text45']
    fnol_data['Asset info'] = temp
    print(fnol_data)
    schema, unmapped = map_to_schema(extracted_fields)
    schema["document_metadata"]["pages"] = pages
    # include unmapped fields for traceability
    schema["_extracted_raw_fields"] = extracted_fields
    schema["_unmapped_fields"] = unmapped
    print(json.dumps(schema, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    main()