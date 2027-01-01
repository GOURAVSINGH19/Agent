import httpx


async def get_shipment_status(http: httpx.AsyncClient, tracking_number: str) -> str:
    response = await http.get(f"/shipments/{tracking_number}")
    response.raise_for_status()
    return response.json()["status"]
