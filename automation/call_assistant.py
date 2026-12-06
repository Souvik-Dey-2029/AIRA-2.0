"""Experimental CallAssistantMode for AIRA.

Strictly opt-in and disabled by default:
- Lists Windows audio input/output devices and optional user-installed virtual
  microphones (e.g., VB-Cable) without ever installing or bundling drivers.
- Provides a pre-call routing test / diagnostic check and reports clearly when
  audio libraries or virtual routing devices are not configured.
- Enforces mandatory AI identity disclosure and explicit participant consent
  before AIRA participates on a call. If declined, AI participation stops
  immediately and notifies Souvik.
- Does not store call audio or transcripts by default.
"""

from __future__ import annotations

import platform
from dataclasses import dataclass, field
from typing import Any, Protocol

from automation.command_queue import ExecutionResult
from automation.context_store import ExecutionContextStore
from automation.logging_utils import audit_logger

try:
    import sounddevice as _sounddevice  # type: ignore[import-not-found]

    SOUNDDEVICE_AVAILABLE = True
except ImportError:
    _sounddevice = None
    SOUNDDEVICE_AVAILABLE = False


DISCLOSURE_MESSAGE = (
    "Hello, I'm Aira, an AI assistant speaking on Souvik's behalf. "
    "Is it okay if I continue this conversation?"
)

VIRTUAL_DEVICE_HINTS = (
    "cable",
    "vb-audio",
    "virtual",
    "voicemeeter",
    "blackhole",
    "loopback",
)


@dataclass(frozen=True)
class AudioDeviceInfo:
    index: int
    name: str
    max_input_channels: int
    max_output_channels: int
    default_samplerate: float = 48000.0
    is_virtual: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "name": self.name,
            "max_input_channels": self.max_input_channels,
            "max_output_channels": self.max_output_channels,
            "default_samplerate": self.default_samplerate,
            "is_virtual": self.is_virtual,
            "kind": (
                "duplex"
                if self.max_input_channels > 0 and self.max_output_channels > 0
                else "input"
                if self.max_input_channels > 0
                else "output"
            ),
        }


class AudioDeviceBackend(Protocol):
    @property
    def is_available(self) -> bool: ...

    def list_devices(self) -> list[AudioDeviceInfo]: ...

    def probe_routing(
        self,
        input_device: str,
        output_device: str,
        virtual_mic_device: str | None,
    ) -> tuple[bool, str, dict[str, Any]]: ...


class SoundDeviceBackend:
    """Real Windows/desktop audio enumeration backend using optional sounddevice."""

    @property
    def is_available(self) -> bool:
        return SOUNDDEVICE_AVAILABLE and _sounddevice is not None

    def list_devices(self) -> list[AudioDeviceInfo]:
        if not self.is_available:
            return []
        devices: list[AudioDeviceInfo] = []
        try:
            raw_devices = _sounddevice.query_devices()
            for idx, dev in enumerate(raw_devices):
                name = str(dev.get("name", f"Device {idx}")).strip()
                in_ch = int(dev.get("max_input_channels", 0) or 0)
                out_ch = int(dev.get("max_output_channels", 0) or 0)
                sr = float(dev.get("default_samplerate", 48000.0) or 48000.0)
                lower = name.lower()
                is_virtual = any(hint in lower for hint in VIRTUAL_DEVICE_HINTS)
                devices.append(
                    AudioDeviceInfo(
                        index=idx,
                        name=name,
                        max_input_channels=in_ch,
                        max_output_channels=out_ch,
                        default_samplerate=sr,
                        is_virtual=is_virtual,
                    )
                )
        except Exception:
            return []
        return devices

    def probe_routing(
        self,
        input_device: str,
        output_device: str,
        virtual_mic_device: str | None,
    ) -> tuple[bool, str, dict[str, Any]]:
        if not self.is_available:
            return (
                False,
                "Audio routing library (sounddevice) is not installed. CallAssistantMode is not configured.",
                {"sounddevice_available": False},
            )
        devices = self.list_devices()
        in_match = next(
            (d for d in devices if d.max_input_channels > 0 and input_device.lower() in d.name.lower()),
            None,
        )
        out_match = next(
            (d for d in devices if d.max_output_channels > 0 and output_device.lower() in d.name.lower()),
            None,
        )
        vmic_match = None
        if virtual_mic_device:
            vmic_match = next(
                (d for d in devices if virtual_mic_device.lower() in d.name.lower()),
                None,
            )

        missing: list[str] = []
        if not in_match:
            missing.append(f"input_device '{input_device}'")
        if not out_match:
            missing.append(f"output_device '{output_device}'")
        if virtual_mic_device and not vmic_match:
            missing.append(f"virtual_mic_device '{virtual_mic_device}'")

        if missing:
            return (
                False,
                f"Audio routing check failed: could not find {', '.join(missing)}.",
                {
                    "input_found": bool(in_match),
                    "output_found": bool(out_match),
                    "virtual_mic_found": bool(vmic_match) if virtual_mic_device else None,
                },
            )

        return (
            True,
            "Audio devices verified for experimental CallAssistantMode routing.",
            {
                "input_device": in_match.to_dict(),
                "output_device": out_match.to_dict(),
                "virtual_mic_device": vmic_match.to_dict() if vmic_match else None,
            },
        )


@dataclass
class CallAssistantState:
    experimental: bool = True
    enabled: bool = False
    input_device: str = ""
    output_device: str = ""
    virtual_mic_device: str = ""
    echo_cancellation: bool = True
    vad_enabled: bool = True
    store_audio: bool = False
    store_transcripts: bool = False
    routing_verified: bool = False
    disclosure_spoken: bool = False
    consent_status: str = "not_started"  # not_started | pending | granted | declined
    ai_participation_allowed: bool = False
    owner_notification_pending: bool = False
    last_diagnostic: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "experimental": self.experimental,
            "enabled": self.enabled,
            "input_device": self.input_device,
            "output_device": self.output_device,
            "virtual_mic_device": self.virtual_mic_device,
            "echo_cancellation": self.echo_cancellation,
            "vad_enabled": self.vad_enabled,
            "store_audio": self.store_audio,
            "store_transcripts": self.store_transcripts,
            "routing_verified": self.routing_verified,
            "disclosure_spoken": self.disclosure_spoken,
            "consent_status": self.consent_status,
            "ai_participation_allowed": self.ai_participation_allowed,
            "owner_notification_pending": self.owner_notification_pending,
            "disclosure_message": DISCLOSURE_MESSAGE,
        }


class CallAssistantMode:
    """Opt-in experimental call audio routing & consent manager."""

    def __init__(
        self,
        context_store: ExecutionContextStore,
        backend: AudioDeviceBackend | None = None,
    ) -> None:
        self.context_store = context_store
        self.backend: AudioDeviceBackend = backend or SoundDeviceBackend()
        self.state = CallAssistantState()

    def capabilities(self) -> dict[str, Any]:
        return {
            "experimental": True,
            "enabled_by_default": False,
            "enabled": self.state.enabled,
            "audio_backend_available": self.backend.is_available,
            "platform": platform.system(),
            "store_audio": self.state.store_audio,
            "store_transcripts": self.state.store_transcripts,
            "requires_disclosure_and_consent": True,
        }

    def status(self) -> ExecutionResult:
        configured = bool(self.state.input_device and self.state.output_device and self.state.routing_verified)
        return ExecutionResult(
            command_id="",
            action="call_assistant_status",
            target="call_assistant",
            ok=True,
            verified=True,
            verification={"configured": configured, "backend_available": self.backend.is_available},
            message=(
                "Experimental CallAssistantMode is currently disabled (default)."
                if not self.state.enabled
                else f"Experimental CallAssistantMode is active (consent: {self.state.consent_status})."
            ),
            data={
                "state": self.state.to_dict(),
                "configured": configured,
                "audio_backend_available": self.backend.is_available,
            },
            context=self.context_store.snapshot(),
        )

    def list_devices(self) -> ExecutionResult:
        if not self.backend.is_available:
            return ExecutionResult(
                command_id="",
                action="call_assistant_list_devices",
                target="call_assistant",
                ok=False,
                verified=False,
                error_code="AUDIO_NOT_CONFIGURED",
                message=(
                    "CallAssistantMode audio enumeration is not configured on this machine. "
                    "Install optional 'sounddevice' and configure a user-installed virtual audio cable if needed."
                ),
                data={"audio_backend_available": False, "devices": []},
                context=self.context_store.snapshot(),
            )

        devices = self.backend.list_devices()
        inputs = [d.to_dict() for d in devices if d.max_input_channels > 0]
        outputs = [d.to_dict() for d in devices if d.max_output_channels > 0]
        virtuals = [d.to_dict() for d in devices if d.is_virtual]

        return ExecutionResult(
            command_id="",
            action="call_assistant_list_devices",
            target="call_assistant",
            ok=True,
            verified=True,
            verification={"device_count": len(devices), "virtual_device_count": len(virtuals)},
            message=(
                f"Found {len(inputs)} input device(s), {len(outputs)} output device(s), "
                f"and {len(virtuals)} virtual audio device(s)."
            ),
            data={
                "inputs": inputs,
                "outputs": outputs,
                "virtual_devices": virtuals,
                "all_devices": [d.to_dict() for d in devices],
            },
            context=self.context_store.snapshot(),
        )

    def configure(
        self,
        input_device: str | None = None,
        output_device: str | None = None,
        virtual_mic_device: str | None = None,
        echo_cancellation: bool | None = None,
        vad_enabled: bool | None = None,
    ) -> ExecutionResult:
        if input_device is not None:
            self.state.input_device = input_device
            self.state.routing_verified = False
        if output_device is not None:
            self.state.output_device = output_device
            self.state.routing_verified = False
        if virtual_mic_device is not None:
            self.state.virtual_mic_device = virtual_mic_device
            self.state.routing_verified = False
        if echo_cancellation is not None:
            self.state.echo_cancellation = bool(echo_cancellation)
        if vad_enabled is not None:
            self.state.vad_enabled = bool(vad_enabled)

        audit_logger.log(
            "call_assistant.configured",
            ok=True,
            echo_cancellation=self.state.echo_cancellation,
            vad_enabled=self.state.vad_enabled,
            has_virtual_mic=bool(self.state.virtual_mic_device),
        )
        return ExecutionResult(
            command_id="",
            action="call_assistant_configure",
            target="call_assistant",
            ok=True,
            verified=True,
            verification={"routing_verified": self.state.routing_verified},
            message=(
                "Updated experimental CallAssistantMode audio settings. "
                "Run the pre-call routing test before enabling."
            ),
            data={"state": self.state.to_dict()},
            context=self.context_store.snapshot(),
        )

    def test_routing(self) -> ExecutionResult:
        if not self.backend.is_available:
            self.state.routing_verified = False
            return ExecutionResult(
                command_id="",
                action="call_assistant_test_routing",
                target="call_assistant",
                ok=False,
                verified=False,
                error_code="AUDIO_NOT_CONFIGURED",
                message=(
                    "CallAssistantMode is not configured: optional audio backend ('sounddevice') is unavailable."
                ),
                data={"state": self.state.to_dict()},
                context=self.context_store.snapshot(),
            )

        if not self.state.input_device or not self.state.output_device:
            self.state.routing_verified = False
            return ExecutionResult(
                command_id="",
                action="call_assistant_test_routing",
                target="call_assistant",
                ok=False,
                verified=False,
                error_code="ROUTING_NOT_CONFIGURED",
                message=(
                    "CallAssistantMode is not configured yet. Select both an input device and output device "
                    "(plus an optional user-installed virtual microphone such as VB-Cable) first."
                ),
                data={"state": self.state.to_dict()},
                context=self.context_store.snapshot(),
            )

        ok, msg, details = self.backend.probe_routing(
            self.state.input_device,
            self.state.output_device,
            self.state.virtual_mic_device or None,
        )
        guardrails = {
            "echo_cancellation": self.state.echo_cancellation,
            "vad_enabled": self.state.vad_enabled,
            "store_audio": False,
            "store_transcripts": False,
        }
        self.state.routing_verified = ok
        self.state.last_diagnostic = {**details, **guardrails}

        audit_logger.log("call_assistant.test_routing", ok=ok)
        return ExecutionResult(
            command_id="",
            action="call_assistant_test_routing",
            target="call_assistant",
            ok=ok,
            verified=ok,
            error_code=None if ok else "ROUTING_CHECK_FAILED",
            verification=self.state.last_diagnostic,
            message=msg,
            data={"state": self.state.to_dict(), "diagnostic": self.state.last_diagnostic},
            context=self.context_store.snapshot(),
        )

    def enable(self) -> ExecutionResult:
        if not self.backend.is_available:
            return ExecutionResult(
                command_id="",
                action="call_assistant_enable",
                target="call_assistant",
                ok=False,
                verified=False,
                error_code="AUDIO_NOT_CONFIGURED",
                message=(
                    "Cannot enable CallAssistantMode because local audio routing is not configured on this machine."
                ),
                data={"state": self.state.to_dict()},
                context=self.context_store.snapshot(),
            )

        if not self.state.routing_verified:
            probe = self.test_routing()
            if not probe.ok:
                return ExecutionResult(
                    command_id="",
                    action="call_assistant_enable",
                    target="call_assistant",
                    ok=False,
                    verified=False,
                    error_code=probe.error_code or "ROUTING_NOT_CONFIGURED",
                    message=f"Cannot enable CallAssistantMode: {probe.message}",
                    data={"state": self.state.to_dict()},
                    context=self.context_store.snapshot(),
                )

        self.state.enabled = True
        self.state.disclosure_spoken = True
        self.state.consent_status = "pending"
        self.state.ai_participation_allowed = False
        self.state.owner_notification_pending = False

        audit_logger.log("call_assistant.enabled", ok=True, consent_status="pending")
        return ExecutionResult(
            command_id="",
            action="call_assistant_enable",
            target="call_assistant",
            ok=True,
            verified=True,
            verification={"routing_verified": True, "consent_required_before_speaking": True},
            message=(
                "Experimental CallAssistantMode enabled in disclosure-first state. "
                f"Speak mandatory disclosure and wait for affirmative consent: \"{DISCLOSURE_MESSAGE}\""
            ),
            data={
                "state": self.state.to_dict(),
                "disclosure_message": DISCLOSURE_MESSAGE,
                "ai_participation_allowed": False,
            },
            context=self.context_store.snapshot(),
        )

    def record_consent(self, consented: bool, participant_response: str | None = None) -> ExecutionResult:
        if not self.state.enabled:
            return ExecutionResult(
                command_id="",
                action="call_assistant_consent",
                target="call_assistant",
                ok=False,
                verified=False,
                error_code="CALL_ASSISTANT_DISABLED",
                message="Experimental CallAssistantMode is currently disabled.",
                data={"state": self.state.to_dict()},
                context=self.context_store.snapshot(),
            )

        if not consented:
            self.state.consent_status = "declined"
            self.state.ai_participation_allowed = False
            self.state.enabled = False
            self.state.owner_notification_pending = True
            audit_logger.log("call_assistant.consent_declined", ok=True)
            return ExecutionResult(
                command_id="",
                action="call_assistant_consent",
                target="call_assistant",
                ok=True,
                verified=True,
                verification={"ai_participation_allowed": False, "notify_owner": True},
                message=(
                    "The other participant declined AI participation. "
                    "Stopped CallAssistantMode immediately — notifying Souvik to take over the call."
                ),
                data={
                    "state": self.state.to_dict(),
                    "notify_owner": True,
                    "ai_participation_allowed": False,
                },
                context=self.context_store.snapshot(),
            )

        self.state.consent_status = "granted"
        self.state.ai_participation_allowed = True
        self.state.owner_notification_pending = False
        audit_logger.log("call_assistant.consent_granted", ok=True)
        return ExecutionResult(
            command_id="",
            action="call_assistant_consent",
            target="call_assistant",
            ok=True,
            verified=True,
            verification={"ai_participation_allowed": True, "store_audio": False, "store_transcripts": False},
            message=(
                "Participant consent recorded. CallAssistantMode may now participate with "
                "echo cancellation and VAD active (no audio or transcript stored)."
            ),
            data={"state": self.state.to_dict(), "ai_participation_allowed": True},
            context=self.context_store.snapshot(),
        )

    def disable(self) -> ExecutionResult:
        self.state.enabled = False
        self.state.ai_participation_allowed = False
        self.state.consent_status = "not_started"
        self.state.disclosure_spoken = False
        audit_logger.log("call_assistant.disabled", ok=True)
        return ExecutionResult(
            command_id="",
            action="call_assistant_disable",
            target="call_assistant",
            ok=True,
            verified=True,
            verification={"enabled": False, "ai_participation_allowed": False},
            message="Stopped and disabled experimental CallAssistantMode immediately.",
            data={"state": self.state.to_dict()},
            context=self.context_store.snapshot(),
        )
