from fastapi import APIRouter, Request, Response, status

from app.services.soap_service import TajSoapService, build_soap_fault

router = APIRouter(prefix = "/soap", tags=["SOAP Bridge"])
soap_service = TajSoapService()

@router.get('/taj-validator')
async def get_taj_validator_wsdl(request: Request) -> Response:
    if "wsdl" in request.query_params:
        service_url = str(request.url).split("?")[0]
        wsdl_xml = soap_service.get_wsdl(service_url=service_url)
        
        return Response(content=wsdl_xml, status_code=status.HTTP_200_OK, media_type="text/xml; charset=utf-8")
    
    fault_xml = build_soap_fault("soap:Client", "Missing '?wsdl' query parameter for GET request. Use POST with SOAP XML payload for validation.")
    
    return Response(content=fault_xml, status_code=status.HTTP_400_BAD_REQUEST, media_type="text/xml; charset=utf-8")

@router.post('/taj-validator')
async def post_taj_validator_soap(request: Request) -> Response:
    raw_body = await request.body()
    status_code, xml_response = soap_service.process_soap_request(raw_body)
    
    return Response(content=xml_response, status_code=status_code, media_type="text/xml; charset=utf-8")