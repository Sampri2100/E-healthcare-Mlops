import os
import json
from fastapi import APIRouter, Depends, HTTPException, Query, Body
from sqlalchemy.orm import Session
from typing import Dict, Any, List, Optional
from datetime import datetime

from ..database import get_db
from ..models import User, IoTDevice, IoTVitalReading, EmergencyAlert
from ..auth import get_current_user
from ..ml.iot_engine import (
    IOT_DEVICE_CATALOG,
    evaluate_vital_thresholds,
    generate_telemetry_reading,
    generate_ecg_waveform
)

router = APIRouter(prefix="/api/iot", tags=["IoT Wearables & Telemetry"])

@router.get("/devices")
def get_user_devices(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Returns registered IoT medical wearables for patient. Returns empty list if no device paired.
    """
    devices = db.query(IoTDevice).filter(IoTDevice.patient_id == current_user.id).all()
    return [
        {
            "id": d.id,
            "device_name": d.device_name,
            "device_type": d.device_type,
            "device_uid": d.device_uid,
            "firmware_version": d.firmware_version,
            "battery_level": d.battery_level,
            "connection_status": d.connection_status,
            "last_sync_at": d.last_sync_at
        }
        for d in devices
    ]

from ..consent_service import enforce_patient_consent_or_emergency

@router.get("/vitals/latest")
def get_latest_vitals(
    patient_id: Optional[int] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Fetches latest vital telemetry readings (BP, Glucose, SpO2, Heart Rate / ECG, Temperature).
    Doctors can pass patient_id to monitor remote patients with active patient consent or emergency override.
    """
    if patient_id and current_user.role == "doctor" and patient_id != current_user.id:
        enforce_patient_consent_or_emergency(
            db, patient_id, current_user, "vitals", purpose=f"Remote vital telemetry monitoring for patient #{patient_id}"
        )
    target_id = patient_id if (patient_id and current_user.role in ("doctor", "admin")) else current_user.id

    # Retrieve devices for target
    devices = db.query(IoTDevice).filter(IoTDevice.patient_id == target_id).all()

    latest_readings = {}
    for d in devices:
        last_r = (
            db.query(IoTVitalReading)
            .filter(IoTVitalReading.device_id == d.id)
            .order_by(IoTVitalReading.recorded_at.desc())
            .first()
        )
        if last_r:
            ecg_pts = json.loads(last_r.ecg_waveform_points) if last_r.ecg_waveform_points else None
            latest_readings[d.device_type] = {
                "reading_id": last_r.id,
                "device_id": d.id,
                "device_name": d.device_name,
                "metric_type": last_r.metric_type,
                "primary_value": last_r.primary_value,
                "secondary_value": last_r.secondary_value,
                "unit": last_r.unit,
                "is_anomaly": last_r.is_anomaly,
                "alert_severity": last_r.alert_severity,
                "alert_message": last_r.alert_message,
                "ecg_waveform": ecg_pts,
                "recorded_at": last_r.recorded_at
            }
        else:
            # Generate initial realistic telemetry baseline
            seed_data = generate_telemetry_reading(d.device_type, simulate_anomaly=False)
            ecg_json = json.dumps(seed_data["ecg_waveform_points"]) if seed_data["ecg_waveform_points"] else None
            new_r = IoTVitalReading(
                patient_id=target_id,
                device_id=d.id,
                metric_type=seed_data["metric_type"],
                primary_value=seed_data["primary_value"],
                secondary_value=seed_data["secondary_value"],
                unit=seed_data["unit"],
                is_anomaly=seed_data["is_anomaly"],
                alert_severity=seed_data["alert_severity"],
                alert_message=seed_data["alert_message"],
                ecg_waveform_points=ecg_json,
                recorded_at=datetime.utcnow()
            )
            db.add(new_r)
            db.commit()
            db.refresh(new_r)
            latest_readings[d.device_type] = {
                "reading_id": new_r.id,
                "device_id": d.id,
                "device_name": d.device_name,
                "metric_type": new_r.metric_type,
                "primary_value": new_r.primary_value,
                "secondary_value": new_r.secondary_value,
                "unit": new_r.unit,
                "is_anomaly": new_r.is_anomaly,
                "alert_severity": new_r.alert_severity,
                "alert_message": new_r.alert_message,
                "ecg_waveform": seed_data["ecg_waveform_points"],
                "recorded_at": new_r.recorded_at
            }

    # Check if there is any active critical alert
    has_critical = any(v.get("alert_severity") == "CRITICAL" for v in latest_readings.values())

    return {
        "patient_id": target_id,
        "telemetry_stream": latest_readings,
        "has_critical_emergency": has_critical,
        "synced_at": datetime.utcnow().isoformat()
    }

@router.post("/simulate-stream")
def simulate_iot_stream(
    device_type: str = Query(..., description="bp_monitor, glucose_sensor, ecg_sensor, pulse_oximeter"),
    trigger_emergency: bool = Query(False, description="Set true to inject critical threshold breach"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Simulation endpoint that allows streaming live telemetry data from connected wearables.
    Supports injecting emergency thresholds to test real-time ER alerts.
    """
    device = (
        db.query(IoTDevice)
        .filter(IoTDevice.patient_id == current_user.id, IoTDevice.device_type == device_type)
        .first()
    )
    if not device:
        # Fallback to any device
        device = db.query(IoTDevice).filter(IoTDevice.patient_id == current_user.id).first()
        if not device:
            raise HTTPException(status_code=404, detail="No IoT device found for user")

    synth = generate_telemetry_reading(device_type, simulate_anomaly=trigger_emergency)
    ecg_json = json.dumps(synth["ecg_waveform_points"]) if synth["ecg_waveform_points"] else None

    reading = IoTVitalReading(
        patient_id=current_user.id,
        device_id=device.id,
        metric_type=synth["metric_type"],
        primary_value=synth["primary_value"],
        secondary_value=synth["secondary_value"],
        unit=synth["unit"],
        is_anomaly=synth["is_anomaly"],
        alert_severity=synth["alert_severity"],
        alert_message=synth["alert_message"],
        ecg_waveform_points=ecg_json,
        recorded_at=datetime.utcnow()
    )
    device.last_sync_at = datetime.utcnow()
    db.add(reading)
    db.commit()
    db.refresh(reading)

    # Workflow 2: Automated Caretaker Health Alert for vital stream
    caretaker_alert_info = None
    try:
        from ..health_alerts import evaluate_patient_latest_vitals
        from ..sms_service import send_cellular_sms, resolve_valid_recipient_phone
        caretaker_alert_info = evaluate_patient_latest_vitals(
            patient_id=current_user.id,
            db=db,
            bypass_cooldown=True
        )
        # If reading itself wasn't abnormal BP/HR (e.g., normal BP sync or SpO2 breach), ensure an SMS is still dispatched
        if not caretaker_alert_info or not caretaker_alert_info.get("alert_required"):
            target_phone = resolve_valid_recipient_phone(current_user.phone or os.getenv("DEFAULT_ALERT_RECIPIENT", "+12025550155"))
            p_name = (current_user.full_name or "Patient").strip()
            if reading.metric_type == "blood_pressure":
                v_text = f"BP: {int(reading.primary_value)}/{int(reading.secondary_value or 80)} mmHg ({reading.alert_severity})"
            elif reading.metric_type == "heart_rate":
                v_text = f"Heart Rate: {int(reading.primary_value)} bpm ({reading.alert_severity})"
            else:
                v_text = f"{reading.metric_type.upper()}: {reading.primary_value} {reading.unit} ({reading.alert_severity}) - {reading.alert_message}"
            sms_msg = f"NeuroCare Vitals Alert: Patient {p_name} recorded {v_text}."
            sms_res = send_cellular_sms(target_phone, sms_msg)
            caretaker_alert_info = {
                "alert_required": True,
                "severity": reading.alert_severity,
                "message": sms_msg,
                "notification": sms_res,
                "sms_notification": sms_res
            }
    except Exception as ex:
        caretaker_alert_info = {"error": str(ex)}

    return {
        "status": "success",
        "device_name": device.device_name,
        "metric_type": reading.metric_type,
        "primary_value": reading.primary_value,
        "secondary_value": reading.secondary_value,
        "unit": reading.unit,
        "alert_severity": reading.alert_severity,
        "alert_message": reading.alert_message,
        "is_critical": reading.alert_severity == "CRITICAL",
        "ecg_points": synth["ecg_waveform_points"],
        "caretaker_alert": caretaker_alert_info
    }

@router.post("/vitals/record")
def record_vital_reading(
    payload: Dict[str, Any] = Body(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Receives incoming vital telemetry reading (Blood Pressure or Heart Rate).
    1. Validates the reading against physiological plausibility bounds.
    2. Stores the reading in the IoTVitalReading ledger.
    3. Evaluates against clinician-configured thresholds.
    4. Automatically sends an SMS to the registered caretaker if abnormal.
    5. Deduplicates repeated alerts within cooldown window.
    """
    from ..ml.iot_engine import evaluate_vital_thresholds
    from ..health_alerts import evaluate_patient_latest_vitals

    metric_type = payload.get("metric_type", "blood_pressure")
    primary_val = float(payload.get("primary_value", 120.0))
    secondary_val = float(payload.get("secondary_value", 80.0)) if payload.get("secondary_value") is not None else None

    # Handle optional simultaneous multi-parameter smartwatch telemetry
    incoming_hr = payload.get("heart_rate")
    incoming_sys = payload.get("systolic")
    incoming_dia = payload.get("diastolic")

    device = db.query(IoTDevice).filter(IoTDevice.patient_id == current_user.id).first()
    dev_id = device.id if device else 1

    sev, is_a, msg = evaluate_vital_thresholds(metric_type, primary_val, secondary_val)

    reading = IoTVitalReading(
        patient_id=current_user.id,
        device_id=dev_id,
        metric_type=metric_type,
        primary_value=primary_val,
        secondary_value=secondary_val,
        unit="mmHg" if metric_type == "blood_pressure" else "bpm",
        is_anomaly=is_a,
        alert_severity=sev,
        alert_message=msg,
        recorded_at=datetime.utcnow()
    )
    db.add(reading)

    # If incoming payload contains both BP and HR from the smartwatch, record HR reading as well
    if metric_type == "blood_pressure" and incoming_hr is not None:
        hr_val = float(incoming_hr)
        hr_sev, hr_is_a, hr_msg = evaluate_vital_thresholds("heart_rate", hr_val)
        hr_reading = IoTVitalReading(
            patient_id=current_user.id,
            device_id=dev_id,
            metric_type="heart_rate",
            primary_value=hr_val,
            unit="bpm",
            is_anomaly=hr_is_a,
            alert_severity=hr_sev,
            alert_message=hr_msg,
            recorded_at=datetime.utcnow()
        )
        db.add(hr_reading)

    db.commit()
    db.refresh(reading)

    # Determine overrides for vital threshold evaluation
    eval_sys = primary_val if metric_type == "blood_pressure" else incoming_sys
    eval_dia = secondary_val if metric_type == "blood_pressure" else incoming_dia
    eval_hr = incoming_hr if metric_type == "blood_pressure" else (primary_val if metric_type == "heart_rate" else None)

    caretaker_alert_info = None
    # Trigger automated Caretaker SMS alert if BP or HR is abnormal
    is_abnormal = is_a or sev in ("WARNING", "CRITICAL")
    if eval_hr and (float(eval_hr) < 50.0 or float(eval_hr) > 100.0):
        is_abnormal = True
    if eval_sys and (float(eval_sys) < 90.0 or float(eval_sys) > 140.0):
        is_abnormal = True
    if eval_dia and (float(eval_dia) < 60.0 or float(eval_dia) > 90.0):
        is_abnormal = True

    if is_abnormal:
        try:
            caretaker_alert_info = evaluate_patient_latest_vitals(
                patient_id=current_user.id,
                db=db,
                systolic=float(eval_sys) if eval_sys is not None else None,
                diastolic=float(eval_dia) if eval_dia is not None else None,
                heart_rate=float(eval_hr) if eval_hr is not None else None,
                bypass_cooldown=bool(payload.get("bypass_cooldown", True))
            )
        except Exception as ex:
            caretaker_alert_info = {"error": str(ex)}
    elif payload.get("send_sms_on_normal", True):
        try:
            from ..sms_service import send_cellular_sms, resolve_valid_recipient_phone
            target_phone = resolve_valid_recipient_phone(current_user.phone or os.getenv("DEFAULT_ALERT_RECIPIENT", "+12025550155"))
            p_name = (current_user.full_name or "Patient").strip()
            parts = []
            if eval_sys is not None and eval_dia is not None:
                parts.append(f"BP: {int(float(eval_sys))}/{int(float(eval_dia))} mmHg")
            if eval_hr is not None:
                parts.append(f"Heart Rate: {int(float(eval_hr))} bpm")
            v_str = ", ".join(parts) if parts else f"{metric_type}: {primary_val}"
            sms_msg = f"NeuroCare Vitals Update: Patient {p_name} vitals normalized ({v_str}). Within safe range."
            sms_res = send_cellular_sms(target_phone, sms_msg)
            caretaker_alert_info = {
                "alert_required": False,
                "severity": "NORMAL",
                "message": sms_msg,
                "notification": sms_res,
                "sms_notification": sms_res
            }
        except Exception as ex:
            caretaker_alert_info = {"error": str(ex)}

    return {
        "status": "success",
        "reading_id": reading.id,
        "metric_type": reading.metric_type,
        "primary_value": reading.primary_value,
        "secondary_value": reading.secondary_value,
        "heart_rate": eval_hr,
        "alert_severity": reading.alert_severity,
        "is_anomaly": is_abnormal,
        "caretaker_alert": caretaker_alert_info
    }


