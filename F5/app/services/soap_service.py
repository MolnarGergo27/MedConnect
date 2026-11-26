import re
from datetime import datetime
from typing import Dict, Optional, Tuple
from xml.sax.saxutils import escape

try:
    from lxml import etree as lxml_etree
    HAS_LXML = True
except ImportError:
    lxml_etree = None  # type: ignore
    HAS_LXML = False

import xml.etree.ElementTree as ET


SOAP_NS = "http://schemas.xmlsoap.org/soap/envelope/"
XSD_NS = "http://www.w3.org/2001/XMLSchema"
WSDL_NS = "http://schemas.xmlsoap.org/wsdl/"
WSDL_SOAP_NS = "http://schemas.xmlsoap.org/wsdl/soap/"
MED_NS = "http://medconnect.local/soap/taj"

UUID_PATTERN = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
TAJ_PATTERN = r"\d{3}[- ]?\d{3}[- ]?\d{3}"


XSD_SCHEMA_STR = f"""<?xml version="1.0" encoding="UTF-8"?>
<xsd:schema xmlns:xsd="{XSD_NS}"
            xmlns:med="{MED_NS}"
            targetNamespace="{MED_NS}"
            elementFormDefault="qualified"
            attributeFormDefault="unqualified">

    <xsd:simpleType name="UuidType">
        <xsd:restriction base="xsd:string">
            <xsd:pattern value="{UUID_PATTERN}"/>
        </xsd:restriction>
    </xsd:simpleType>

    <xsd:simpleType name="TajNumberType">
        <xsd:restriction base="xsd:string">
            <xsd:pattern value="{TAJ_PATTERN}"/>
        </xsd:restriction>
    </xsd:simpleType>

    <xsd:complexType name="ValidateTajRequestType">
        <xsd:sequence>
            <xsd:element name="patientId" type="med:UuidType" minOccurs="1" maxOccurs="1"/>
            <xsd:element name="tajNumber" type="med:TajNumberType" minOccurs="1" maxOccurs="1"/>
            <xsd:element name="requestTimestamp" type="xsd:dateTime" minOccurs="1" maxOccurs="1"/>
        </xsd:sequence>
    </xsd:complexType>

    <xsd:complexType name="ValidateTajResponseType">
        <xsd:sequence>
            <xsd:element name="patientId" type="med:UuidType"/>
            <xsd:element name="normalizedTaj" type="xsd:string"/>
            <xsd:element name="isValidTaj" type="xsd:boolean"/>
            <xsd:element name="insuranceStatus" type="xsd:string"/>
            <xsd:element name="coverageType" type="xsd:string"/>
            <xsd:element name="lampColor" type="xsd:string"/>
        </xsd:sequence>
    </xsd:complexType>

    <xsd:element name="ValidateTajRequest" type="med:ValidateTajRequestType"/>
    <xsd:element name="ValidateTajResponse" type="med:ValidateTajResponseType"/>

</xsd:schema>
"""


def validate_hungarian_taj_checksum(taj: str) -> bool:
    if not isinstance(taj, str):
        return False

    digits = re.sub(r"[- ]", "", taj)
    if len(digits) != 9 or not digits.isdigit():
        return False

    weights = (3, 7, 3, 7, 3, 7, 3, 7)
    total = sum(int(digits[i]) * weights[i] for i in range(8))
    check_digit = total % 10

    return check_digit == int(digits[8])

def _is_valid_xsd_datetime(value: str) -> bool:
    dt_regex = re.compile(r"^-?\d{4,}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?$")
    
    if not dt_regex.match(value):
        return False
    try:
        normalized = value.replace("Z", "+00:00")
        datetime.fromisoformat(normalized)
        return True
    except ValueError:
        return False

def _validate_with_elementtree_fallback(payload_xml_bytes: bytes) -> Tuple[bool, Optional[str]]:
    """
    Clean standard library XSD-validation fallback, if lxml package is not available.
    """
    try:
        root = ET.fromstring(payload_xml_bytes)
    except ET.ParseError as exc:
        return False, f"XML ParseError: {exc}"

    expected_root_tag = f"{{{MED_NS}}}ValidateTajRequest"
    if root.tag != expected_root_tag:
        return False, f"Expected root element '{expected_root_tag}', got '{root.tag}'."

    expected_children = [
        f"{{{MED_NS}}}patientId",
        f"{{{MED_NS}}}tajNumber",
        f"{{{MED_NS}}}requestTimestamp",
    ]
    actual_children = list(root)
    actual_tags = [child.tag for child in actual_children]

    if actual_tags != expected_children:
        return (
            False,
            f"Invalid element sequence. Expected {expected_children}, got {actual_tags}.",
        )

    for child in actual_children:
        if len(child) > 0:
            return False, f"Element '{child.tag}' must contain simple text, not child elements."

    patient_id = (actual_children[0].text or "").strip()
    taj_number = (actual_children[1].text or "").strip()
    req_timestamp = (actual_children[2].text or "").strip()

    if not re.fullmatch(UUID_PATTERN, patient_id):
        return False, f"Element 'med:patientId' value '{patient_id}' does not match UUID pattern."

    if not re.fullmatch(TAJ_PATTERN, taj_number):
        return False, f"Element 'med:tajNumber' value '{taj_number}' does not match TAJ pattern."

    if not _is_valid_xsd_datetime(req_timestamp):
        return False, f"Element 'med:requestTimestamp' value '{req_timestamp}' is not a valid xsd:dateTime."

    return True, None


def validate_soap_xml_against_xsd(raw_xml: bytes) -> Tuple[bool, Optional[str], Optional[Dict[str, str]]]:
    """
    Extracts soap:Envelope / soap:Body / med:ValidateTajRequest, validates the embedded body against xsd schema.
    if the validation is succesful return with the extracted fields.
    """
    try:
        envelope = ET.fromstring(raw_xml)
    except ET.ParseError as exc:
        return False, f"Malformed SOAP XML: {exc}", None

    if envelope.tag != f"{{{SOAP_NS}}}Envelope":
        return False, f"Root element must be '{{{SOAP_NS}}}Envelope', got '{envelope.tag}'.", None

    body = envelope.find(f"{{{SOAP_NS}}}Body")
    if body is None:
        return False, "Missing required 'soap:Body' element.", None

    body_children = list(body)
    if len(body_children) != 1:
        return False, f"'soap:Body' must contain exactly one payload element, found {len(body_children)}.", None

    request_elem = body_children[0]
    if request_elem.tag != f"{{{MED_NS}}}ValidateTajRequest":
        return False, f"Unexpected SOAP Body element '{request_elem.tag}'.", None

    payload_bytes = ET.tostring(request_elem, encoding="utf-8")

    if HAS_LXML:
        try:
            schema_doc = lxml_etree.XML(XSD_SCHEMA_STR.encode("utf-8"))
            schema = lxml_etree.XMLSchema(schema_doc)
            payload_doc = lxml_etree.fromstring(payload_bytes)
            if not schema.validate(payload_doc):
                error_messages = "; ".join(err.message for err in schema.error_log)
                return False, error_messages or "XSD schema validation failed.", None
        except lxml_etree.XMLSyntaxError as exc:
            return False, f"XML Syntax Error: {exc}", None
    else:
        is_valid, err_msg = _validate_with_elementtree_fallback(payload_bytes)
        if not is_valid:
            return False, err_msg, None

    extracted = {
        "patientId": (request_elem.findtext(f"{{{MED_NS}}}patientId") or "").strip(),
        "tajNumber": (request_elem.findtext(f"{{{MED_NS}}}tajNumber") or "").strip(),
        "requestTimestamp": (request_elem.findtext(f"{{{MED_NS}}}requestTimestamp") or "").strip(),
    }
    return True, None, extracted


def build_soap_fault(fault_code: str, fault_string: str) -> str:
    safe_code = escape(fault_code)
    safe_string = escape(fault_string)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<soap:Envelope xmlns:soap="{SOAP_NS}">
    <soap:Body>
        <soap:Fault>
            <faultcode>{safe_code}</faultcode>
            <faultstring>{safe_string}</faultstring>
        </soap:Fault>
    </soap:Body>
</soap:Envelope>"""


def build_validate_taj_response(
    patient_id: str,
    normalized_taj: str,
    is_valid_taj: bool,
    insurance_status: str,
    coverage_type: str,
    lamp_color: str,
) -> str:
    bool_str = "true" if is_valid_taj else "false"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<soap:Envelope xmlns:soap="{SOAP_NS}" xmlns:med="{MED_NS}">
    <soap:Body>
        <med:ValidateTajResponse>
            <med:patientId>{escape(patient_id)}</med:patientId>
            <med:normalizedTaj>{escape(normalized_taj)}</med:normalizedTaj>
            <med:isValidTaj>{bool_str}</med:isValidTaj>
            <med:insuranceStatus>{escape(insurance_status)}</med:insuranceStatus>
            <med:coverageType>{escape(coverage_type)}</med:coverageType>
            <med:lampColor>{escape(lamp_color)}</med:lampColor>
        </med:ValidateTajResponse>
    </soap:Body>
</soap:Envelope>"""


class TajSoapService:
    """
    Hungarian TAJ validator and NEAK legal relationship simulator SOAP 1.1 service.
    """

    def __init__(self) -> None:
        self._insurance_registry: Dict[str, Dict[str, str]] = {
            "123456788": {
                "status": "ACTIVE",
                "coverage_type": "STANDARD_STATE",
                "lamp": "GREEN",
            },
            "037687210": {
                "status": "SUSPENDED",
                "coverage_type": "UNPAID_CONTRIBUTION",
                "lamp": "RED",
            },
        }

    def get_wsdl(self, service_url: str) -> str:
        """
        Returns full WSDL 1.1 document with embedded XSD schema,
        message-, portType-, binding- and service definitions.
        """
        safe_url = escape(service_url)
        schema_without_decl = "\n".join(
            line for line in XSD_SCHEMA_STR.splitlines() if not line.strip().startswith("<?xml")
        )

        return f"""<?xml version="1.0" encoding="UTF-8"?>
<wsdl:definitions xmlns:wsdl="{WSDL_NS}"
                  xmlns:soap="{WSDL_SOAP_NS}"
                  xmlns:xsd="{XSD_NS}"
                  xmlns:tns="{MED_NS}"
                  targetNamespace="{MED_NS}"
                  name="TajValidationService">

    <wsdl:types>
{schema_without_decl}
    </wsdl:types>

    <wsdl:message name="ValidateTajInputMessage">
        <wsdl:part name="parameters" element="tns:ValidateTajRequest"/>
    </wsdl:message>

    <wsdl:message name="ValidateTajOutputMessage">
        <wsdl:part name="parameters" element="tns:ValidateTajResponse"/>
    </wsdl:message>

    <wsdl:portType name="TajValidationPortType">
        <wsdl:operation name="ValidateTaj">
            <wsdl:input message="tns:ValidateTajInputMessage"/>
            <wsdl:output message="tns:ValidateTajOutputMessage"/>
        </wsdl:operation>
    </wsdl:portType>

    <wsdl:binding name="TajValidationSoapBinding" type="tns:TajValidationPortType">
        <soap:binding style="document" transport="http://schemas.xmlsoap.org/soap/http"/>
        <wsdl:operation name="ValidateTaj">
            <soap:operation soapAction="{MED_NS}/ValidateTaj"/>
            <wsdl:input>
                <soap:body use="literal"/>
            </wsdl:input>
            <wsdl:output>
                <soap:body use="literal"/>
            </wsdl:output>
        </wsdl:operation>
    </wsdl:binding>

    <wsdl:service name="TajValidationService">
        <wsdl:documentation>Magyar TAJ CDV és biztosítási jogviszony ellenőrző SOAP szolgáltatás</wsdl:documentation>
        <wsdl:port name="TajValidationSoapPort" binding="tns:TajValidationSoapBinding">
            <soap:address location="{safe_url}"/>
        </wsdl:port>
    </wsdl:service>

</wsdl:definitions>"""

    def process_soap_request(self, raw_xml: bytes) -> Tuple[int, str]:
        """
        Processes the incoming SOAP XML requests:
        1. Run XSD schema validation.
        2. If error occurs response with 400 + SOAP Fault.
        3. TAJ CDV check.
        4. Register query and SOAP response compilation.
        """
        is_valid_xsd, err, data = validate_soap_xml_against_xsd(raw_xml)
        if not is_valid_xsd or data is None:
            return 400, build_soap_fault("soap:Client", f"XSD Validation Error: {err}")

        patient_id = data["patientId"]
        raw_taj = data["tajNumber"]
        normalized_taj = re.sub(r"[- ]", "", raw_taj)

        if not validate_hungarian_taj_checksum(normalized_taj):
            response_xml = build_validate_taj_response(
                patient_id=patient_id,
                normalized_taj=normalized_taj,
                is_valid_taj=False,
                insurance_status="INVALID_CHECKSUM",
                coverage_type="NONE",
                lamp_color="RED",
            )
            return 200, response_xml

        record = self._insurance_registry.get(
            normalized_taj,
            {
                "status": "ACTIVE",
                "coverage_type": "STANDARD_STATE",
                "lamp": "GREEN",
            },
        )

        response_xml = build_validate_taj_response(
            patient_id=patient_id,
            normalized_taj=normalized_taj,
            is_valid_taj=True,
            insurance_status=record["status"],
            coverage_type=record["coverage_type"],
            lamp_color=record["lamp"],
        )
        return 200, response_xml