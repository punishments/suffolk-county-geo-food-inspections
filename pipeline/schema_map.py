"""Per-year source schema mappings. Every source field name is listed explicitly so that
schema drift is visible in one place. Columns not listed here are preserved in raw/ only."""

YEAR_SCHEMAS = {
    2016: dict(id="Permit_Number", name="Restaurant_Name", address="Restaurant_Address",
               city="Restaurant_City", zip="Restaurant_Zip", date="Last_Inspection_Date",
               section="NYS_Section", text="Violation_Text", id_scheme="permit_number",
               extra=["Permit_Status", "Enforcement_Status", "Issue_Date", "Expire_Date"]),
    2017: dict(id="FACILITY_ID", name="FACILITY_NAME", address="ADDRESS", city="CITY", zip="zip",
               date="Inspection_Date", section="SC_Sanitary_Code_Section", text="Violation_Text",
               id_scheme="facility_id", extra=[]),
    2018: dict(id="FACILITYID", name="FACILITYNAME", address="ADDRESS", city="CITY", zip="ZIP",
               date="INSPECTIONDATE", section="SANITARYCODE", text="VIOLATION",
               id_scheme="facility_id", extra=[]),
    2019: dict(id="FACILITID", name="FACILITYNAME", address="ADDRESS", city="CITY", zip="ZIP",
               date="INSPECTIONDATE", section="SANITARYCODE", text="VIOLATION",
               id_scheme="facility_id", extra=[]),
    2020: dict(id="FACILITY_ID", name="FACILITY_NAME", address="ADDRESS", city="CITY", zip="zip",
               date="Inspection_Date", section="SC_Sanitary_Code_Section", text="Violation_Text",
               id_scheme="facility_id", extra=[]),
    2021: dict(id="FACILITY_ID", name="FACILITY_NAME", address="ADDRESS", city="CITY", zip="zip",
               date="Inspection_Date", section="SC_Sanitary_Code_Section", text="Violation_Text",
               id_scheme="facility_id", extra=[]),
    2022: dict(id="FACILITY_ID", name="FACILITY_NAME", address="ADDRESS", city="CITY", zip="zip",
               date="Inspection_Date", section="SC_Sanitary_Code_Section", text="Violation_Text",
               id_scheme="facility_id", extra=[]),
    2023: dict(id="FACILITY_ID", name="FACILITY_NAME", address="ADDRESS", city="CITY", zip="zip",
               date="Inspection_Date", section="SC_Sanitary_Code_Section", text="Violation_Text",
               id_scheme="facility_id", extra=[]),
    2024: dict(id="FacilityID", name="FacilityName", address="Address", city="City", zip="Zip",
               date="InspectionDate", section="SCSanitaryCodeSection", text="ViolationText",
               id_scheme="facility_id", extra=[]),
    2025: dict(id="Facility_ID", name="FACILITY_NAME", address="Address", city="City", zip="Zip",
               date="Inspection_Date", section="SC_Sanitary_Code_Section", text="Violation_Text",
               id_scheme="facility_id", extra=[]),
}
# Only these layers carry point geometry in the service response.
SPATIAL_YEARS = {2025}
