#pragma once

class ATianmenGrayboxTruck;

// Startup-only diagnostic. Normal games never open a socket or wait for Python.
bool RunTianmenBridgeProbe(ATianmenGrayboxTruck& Truck);
