from urllib.parse import urlencode

import requests
from django.http import JsonResponse
from django.views.decorators.http import require_GET

from trips.optimizer import NoReachableStation
from trips.planner import InvalidLocation, plan_trip


@require_GET
def trip(request):
    start, finish = request.GET.get("start"), request.GET.get("finish")
    if not (start and finish):
        return JsonResponse({"error": "Both start and finish are required."}, status=400)
    try:
        plan = plan_trip(start, finish)
        return JsonResponse({**plan, "map_url": request.build_absolute_uri(f"/map?{urlencode({'start': start, 'finish': finish})}")})
    except InvalidLocation as error:
        return JsonResponse({"error": str(error)}, status=400)
    except NoReachableStation as error:
        return JsonResponse({"error": str(error)}, status=422)
    except requests.RequestException:
        return JsonResponse({"error": "The routing provider is unavailable. Try again later."}, status=502)
