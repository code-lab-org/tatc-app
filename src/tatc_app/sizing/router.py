"""
Router specifications for the endpoint to size the spacecraft of a design: a
first check that its satellites are feasible. It responds at once, as sizing
takes milliseconds.

@author: Paul T. Grogan <paul.grogan@asu.edu>
"""

from typing import List

from fastapi import APIRouter

from .schemas import SizingRequest, SystemSize
from .size import size_system

router = APIRouter()


@router.post("/spacecraft", response_model=List[SystemSize])
def size_design(request: SizingRequest):
    """
    Endpoint to size the spacecraft of satellites and constellations for their
    orbits and lives: their propellant and launch mass, the lifetimes of their
    orbits, their power, and the constraints they violate. A spacecraft that
    cannot be sized has the values it is missing, or the problem, instead.

    Args:
        request (SizingRequest): The satellites and assumptions.

    Returns:
        List[SystemSize]: The size of the spacecraft of each satellite or
            constellation.
    """
    return [
        size_system(system, request.assumptions, request.start)
        for system in request.satellites
    ]
