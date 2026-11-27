"""HTTP resources and latest-state WebSocket for the local laboratory."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect, UploadFile, File, Form, Query, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, FileResponse, Response
from .ui_assets import LaboratoryUIFiles
from pydantic import Field

from .contracts import Contract, Number, PERSISTED_CONTRACTS, PerceptionSettings, Preset
from .routing import PreparedRoutes
from .store import RevisionConflict, SessionStore
from .a2ui import local_request as _local_request, router as a2ui_router
from .controls import Command as ControlCommand, SetFaceFundamental, apply_control, controls_state
from ..drivers.spatializer import BeaconStateReader
from .evaluation.pcm import PCMSettings
from .evaluation.profiles import EvaluationProfile
from .evaluation.packages import PackageService, Selection as PackageSelection, CreateRequest as PackageCreateRequest, preview as package_preview
from .evaluation.video_export import Settings as ComparisonExportSettings
from .camera_devices import CameraDevices, HostCameraControls
from .capture import CaptureSettings, CaptureSession
from .capture_export import ExportSettings, CaptureExports
from .capture_profiles import CaptureProfile
from .recording_storage import RecordingStorage, RecordingPreferences, CopyBusy, PickRequest as RecordingPickRequest, SaveRequest as RecordingSaveRequest
from .research.grassmann import Settings as GrassmannSettings
from .research.service import ResearchService
from .research.grassmann_compare import ComparisonRequest as R01ComparisonRequest
from .research.coincidence_compare import ComparisonRequest as R03ComparisonRequest
from .research.relational_bank import Settings as RelationalSettings
from .research.relational_service import RelationalService
from .research.activation_service import ActivationService
from .research.sai_fourier import FourierService, Settings as FourierSettings
from .research.sai_body_fourier import BodyFourierService, SourceRequest as BodyFourierRequest, Settings as BodyFourierSettings, freeze as freeze_body_fourier
from .research.spatial_adapter import Request as SpatialAdapterRequest, convert as convert_spatial, SourceRequest as SpatialSourceRequest, from_library as spatial_from_library
from .research.spatial_observations import Stream as SpatialStream
from .research.spatial_compare_service import SpatialCompareService, Selection as SpatialCompareSelection, SaveRequest as SpatialComparisonSaveRequest
from .research.spatial_compare_run import Input as SpatialComparisonInput
from .research.neuro_csv import Request as NeuroCSVRequest, convert as convert_neuro_csv
from .research.neuro_csv_archive import CSVService
from .research.neuro_service import NeuroService
from .research.neuro_snr_run import SNRService
from .research.heldout_service import HeldoutService, SequenceSelection
from .research.heldout_compare import ComparisonRequest as HeldoutComparisonRequest
from .research.heldout import Request as HeldoutRequest, synthetic as heldout_synthetic, nonlinear_synthetic as heldout_nonlinear
from .research.physiology_sensitivity import Request as PhysiologySensitivityRequest, calculate as calculate_physiology_sensitivity
from .research.physiology_sensitivity_service import SensitivityService as PhysiologySensitivityService
from .research.physiology_service import PhysiologyService
from .research.physiology_csv import Request as PhysiologyCSVRequest, convert as convert_physiology_csv
from .research.physiology_csv_archive import CSVService as PhysiologyCSVService
from .research.physiology import Request as PhysiologyRequest, calculate as calculate_physiology
from .research.neuro_observations import Stream as NeuroStream, inspect as inspect_neuro
from .research.neuro_snr import Config as NeuroSNRConfig, calculate as calculate_neuro_snr
from .research.experience_pair_design import Request as ExperiencePairDesignRequest, preview as preview_pair_design
from .research.experience_pair_design_presets import PairDesignPresets, Preset as PairDesignPreset
from .research.experience_pairs_service import PairService, SaveRequest as ExperiencePairSaveRequest
from .research.experience_pairs import Selection as ExperiencePairSelection, preview as preview_experience_pairs
from .research.experience_analysis_service import AnalysisService, SaveRequest as ExperienceAnalysisSaveRequest
from .research.experience_analysis import Selection as ExperienceAnalysisSelection, analyze as analyze_experience
from .research.experience_response import Request as FrozenExperienceResponse
from .research.experience_response_service import ResponseService
from .research.experience_transport import Trace as ExperienceTrace
from .research.experience_transport_service import TransportService
from .research.experience_playback import playback as experience_playback
from .research.experience_sources import Selection as ExperienceSourceSelection
from .research.experience_service import ExperienceService, SaveRequest as ExperienceSaveRequest
from .research.experience_presets import ExperiencePresets, Preset as ExperiencePreset
from .research.experience_protocol import Request as ExperienceRequest, ResponseRequest as ExperienceResponseRequest, schedule as experience_schedule, validate_response as validate_experience_response
from .research.spatial_clock_apply import Request as SpatialClockApplyRequest, apply as apply_spatial_clock
from .research.spatial_clock_service import SpatialClockService, SaveRequest as SpatialClockSaveRequest
from .research.spatial_clock_fit import Request as SpatialClockFitRequest, fit as fit_spatial_clock
from .research.spatial_presets import SpatialViewPresets, Preset as SpatialViewPreset, SpatialComparisonPresets, ComparisonPreset
from .research.spatial_service import SpatialService, ClockSaveRequest as SpatialClockConversionSaveRequest, SourceSaveRequest as SpatialSourceSaveRequest, SaveRequest as SpatialSaveRequest
from .research.rope_compare_service import RopeCompareService
from .research.rope_flow_paired_service import RopeFlowPairedService, Selection as RopeFlowPairedSelection
from .research.rope_flow_benchmark_service import RopeFlowBenchmarkService, Selection as RopeFlowBenchmarkSelection
from .research.rope_flow_service import RopeFlowService
from .research.rope_flow_presets import RopeFlowPresets,Preset as RopeFlowPreset
from .research.rope_flow_verification import RopeFlowVerification
from .research.rope_flow_run import Request as RopeFlowRequest
from .research.rope_path_service import RopePathService
from .research.rope_path import Settings as RopePathSettings
from .research.rope_mask_service import RopeMaskService
from .research.rope_mask_run import Request as RopeMaskRunRequest
from .research.rope_mask import Settings as RopeMaskSettings
from .research.rope_jobs import RopeJobs
from .research.spatial_service import MultiviewSaveRequest as MultiviewConversionRequest
from .research.spatial_multiview_service import MultiviewService, StartRequest as MultiviewStartRequest
from .research.spatial_multiview import Request as MultiviewRequest, Settings as MultiviewSettings, calculate as triangulate_multiview, synthetic_request as multiview_example
from .research.rope_reader import RopeReader
from .research.rope_service import RopeService
from .research.rope_annotations import Annotation as RopeAnnotation
from .research.membrane_service import MembraneService
from .research.membrane_transfer_service import TransferService
from .research.membrane_controls_service import ControlService
from .research.membrane_readout_service import ReadoutService
from .research.membrane_readout import Config as ReadoutConfig, Request as ReadoutRequest
from .research.membrane_labels import Request as LabelRequest, catalog as label_catalog, calculate as calculate_label
from .research.membrane_controls import Request as ControlRequest
from .research.membrane_transfer import Request as TransferRequest
from .research.membrane_pcm import Request as MembraneRequest
from .research.activation_bank import Settings as ActivationSettings,schedules as activation_schedules
from .research.resonator_service import ResonatorService
from .research.resonators import Settings as ResonatorSettings
from .research.excitation import Settings as ExcitationSettings
from .research.resonator_render import Settings as ResonatorRenderSettings
from .research.parameter_render import Settings as MappingSettings
from .research.model_projection import Request as ModelProjectionRequest
from .research.model_projection import Configuration as ModelProjectionConfiguration
from .research.relational_input import EndpointRequest
from .research.body import BodyRequest
from .research.candidate_input import CandidateRequest, candidate_snapshot
from .research.coincidence import content_hash
from .research.coincidence_service import CoincidenceService
from .research.mark_input import verified_marks, verify_source_binding


class RevisionRequest(Contract):
    expected_revision: int = Field(ge=0)


class ConfigurationRequest(RevisionRequest):
    preset: Preset


class MacroRequest(RevisionRequest):
    value: Number = Field(ge=0, le=1)


class MarkRequest(Contract):
    category: Literal["note","preparation","deployment","release","experience"] = "note"
    text: str = Field(min_length=1, max_length=500)


class VideoRequest(Contract):
    path: str
    perception: PerceptionSettings
    force: bool = False


class EvaluationSegment(Contract):
    asset_id: str
    person_id: str
    start_s: Number = Field(default=0, ge=0)
    end_s: Number = Field(gt=0)
    calibration_id: str | None = None


class EvaluationRequest(Contract):
    preset_ids: list[str] = Field(min_length=1, max_length=32)
    segments: list[EvaluationSegment] = Field(min_length=1, max_length=32)
    control_hz: int = Field(default=60, ge=10, le=240)
    preroll_s: Number = Field(default=2, ge=0, le=30)
    pcm: PCMSettings = Field(default_factory=PCMSettings)
    max_runs_per_invocation: int = Field(default=1024, ge=1, le=1024)


class EvaluationResumeRequest(Contract):
    max_runs: int | None = Field(default=None, ge=1, le=1024)


class CoincidenceRequest(Contract):
    candidate: CandidateRequest
    source_id: str = Field(min_length=1)
    person_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    observed_epoch: int = Field(ge=0)
    category: Literal["note", "preparation", "deployment", "release", "experience"]
    through_sequence: int = Field(ge=0)
    mark_support: list[Annotated[list[Number], Field(min_length=2, max_length=2)]] = Field(min_length=1, max_length=500)
    control_offsets_s: list[Number] = Field(default_factory=list, max_length=16)
    tolerance_s: Number = Field(default=.2, ge=0, le=10)
    mark_offset_s: Number = Field(default=0, ge=-10, le=10)
    timing_half_width_s: Number = Field(default=0, ge=0, le=5)
    timing_steps_per_side: int = Field(default=2, ge=1, le=8)


class RelationalBodyRequest(Contract):
    settings: RelationalSettings = Field(default_factory=RelationalSettings)
    selection: EndpointRequest


class ResonatorSelection(Contract):
    evaluation_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    run_index: int = Field(ge=0)
    signal_id: str = Field(min_length=1,max_length=200)
    start_s: Number = Field(default=0,ge=0)
    end_s: Number = Field(gt=0)


class ResonatorRequest(Contract):
    selection: ResonatorSelection
    resonators: ResonatorSettings = Field(default_factory=ResonatorSettings)
    excitation: ExcitationSettings = Field(default_factory=ExcitationSettings)
    render: ResonatorRenderSettings = Field(default_factory=ResonatorRenderSettings)
    mapping: MappingSettings | None = None


class ActivationConfig(Contract):
    schema_version:Literal[1]=1
    settings:ActivationSettings=Field(default_factory=ActivationSettings)


class MembranePlayback(Contract):
    follow_audio:bool=False
    loop_audio:bool=False
    color_scale:Number=Field(default=10000,ge=0,le=1e12)


class TransferConfig(Contract):
    schema_version:Literal[1]=1
    settings:TransferRequest=Field(default_factory=TransferRequest)


class ControlConfig(Contract):
    schema_version:Literal[1]=1
    settings:ControlRequest=Field(default_factory=ControlRequest)


class MembraneConfig(Contract):
    schema_version:Literal[1]=1
    settings:MembraneRequest=Field(default_factory=lambda:MembraneRequest(stop_sample_exclusive=48000))
    playback:MembranePlayback=Field(default_factory=MembranePlayback)


class RopeSave(Contract):
    media_id: str
    annotation: RopeAnnotation
    parent_id: str | None = None


class RopePath(Contract):
    media_id: str
    mask_id: str
    settings: RopePathSettings


class RopeMaskSave(Contract):
    media_id: str
    request: RopeMaskRunRequest


class RopeMask(Contract):
    media_id: str
    read_id: str
    settings: RopeMaskSettings = Field(default_factory=RopeMaskSettings)


class RopeCompare(Contract):
    reference_id: str
    candidate_id: str
    samples_per_segment: int = Field(default=32,ge=2,le=64)


class RopeFlowStart(Contract):
    media_id:str
    request:RopeFlowRequest
    idempotency_key:str|None=Field(default=None,pattern='^[a-f0-9]{32}$')


class RopeRead(Contract):
    media_id: str
    frame_index: int | None = Field(default=None,ge=0)
    sha256: str | None = Field(default=None,pattern="^[a-f0-9]{64}$")


class RopeBinding(Contract):
    media_id: str


class MembraneStart(Contract):
    source_run_id:str
    settings:MembraneRequest


class MembraneEvaluationStart(Contract):
    evaluation_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    run_index: int = Field(ge=0)
    settings: MembraneRequest


class ResonatorConfig(Contract):
    schema_version: Literal[1] = 1
    resonators: ResonatorSettings = Field(default_factory=ResonatorSettings)
    excitation: ExcitationSettings = Field(default_factory=ExcitationSettings)
    render: ResonatorRenderSettings = Field(default_factory=ResonatorRenderSettings)
    mapping: MappingSettings | None = None


class CameraRequest(Contract):
    device_id: str | None = Field(default=None,pattern=r'^cam-[a-f0-9]{32}$')
    index: int = Field(default=0, ge=0, le=32)
    perception: PerceptionSettings


class TransportRequest(Contract):
    playing: bool | None = None
    position_s: Number | None = Field(default=None, ge=0)
    loop: bool | None = None
    tracked_prefix: bool | None = None


class SourcePreferencesRequest(Contract):
    default_person: Literal["best_coverage", "first"] = "best_coverage"
    autoplay_video: bool = True


class PersonRequest(Contract):
    person_id: str


class CalibrationRequest(Contract):
    reuse_id: str | None = None


class PresetApplyRequest(RevisionRequest):
    calibration_policy: Literal["auto", "saved", "current"] = "auto"


def create_app(data_dir: Path, *, store: SessionStore | None = None, runtime=None,
               perception: PerceptionSettings | None = None, ui_dir: Path | None = None,
               capture_client_factory=None, spatializer_osc_port: int | None = None, spatializer_write=False) -> FastAPI:
    spatializer = BeaconStateReader(spatializer_osc_port) if spatializer_osc_port is not None else None
    session = store or SessionStore(data_dir, prepare=PreparedRoutes)
    capture = CaptureSession(data_dir, session, runtime, client_factory=capture_client_factory) if runtime is not None else None
    exports = CaptureExports(capture) if capture is not None else None
    recording = RecordingStorage(data_dir,exports)
    from .audio import ShaperOutputControl
    shaper_output = ShaperOutputControl(runtime, capture) if runtime is not None else None
    research = ResearchService(data_dir)
    coincidence = CoincidenceService(data_dir)
    relational = RelationalService(data_dir)
    resonators = ResonatorService(data_dir)
    activation = ActivationService(data_dir)
    sai_fourier = FourierService(data_dir)
    sai_body_fourier = BodyFourierService(data_dir)
    evaluation_packages = PackageService(data_dir)
    membrane = MembraneService(data_dir)
    transfer = TransferService(data_dir)
    controls = ControlService(data_dir)
    spatial_presets = SpatialViewPresets(data_dir)
    spatial_comparison_presets = SpatialComparisonPresets(data_dir)
    spatial_clock_runs = SpatialClockService(data_dir)
    experience_presets = ExperiencePresets(data_dir)
    experience_protocols = ExperienceService(data_dir)
    experience_transports = TransportService(data_dir)
    experience_responses = ResponseService(data_dir)
    experience_analyses = AnalysisService(data_dir)
    experience_pairs = PairService(data_dir)
    pair_design_presets = PairDesignPresets(data_dir)
    neuro_observations = NeuroService(data_dir)
    neuro_snr_records = SNRService(data_dir)
    neuro_csv_records = CSVService(data_dir)
    physiology_sensitivity = PhysiologySensitivityService(data_dir)
    physiology_measurements = PhysiologyService(data_dir)
    physiology_csv = PhysiologyCSVService(data_dir)
    heldout = HeldoutService(data_dir)
    spatial_comparisons = SpatialCompareService(data_dir)
    spatial_runs = SpatialService(data_dir)
    multiview_runs = MultiviewService(data_dir)
    rope = RopeService(data_dir)
    rope_reader = RopeReader()
    rope_jobs = RopeJobs(rope_reader)
    rope_comparisons = RopeCompareService(data_dir)
    rope_masks = RopeMaskService(data_dir,rope_reader)
    rope_paths = RopePathService(data_dir)
    rope_flow = RopeFlowService(data_dir,rope_reader)
    rope_flow_benchmarks = RopeFlowBenchmarkService(data_dir, rope, rope_flow)
    rope_flow_paired = RopeFlowPairedService(data_dir, rope_flow_benchmarks)
    rope_flow_presets = RopeFlowPresets(data_dir)
    rope_flow_verification = RopeFlowVerification(rope_flow,rope_reader)
    evaluation = None
    comparison_exports = None
    if runtime is not None:
        from .evaluation.service import EvaluationService
        evaluation = EvaluationService(data_dir, session, runtime.library)
        from .evaluation.video_exports import VideoExports
        comparison_exports = VideoExports(data_dir, evaluation)
    readouts = ReadoutService(data_dir, membrane, evaluation)

    @asynccontextmanager
    async def lifespan(app):
        if runtime is not None:
            runtime.start()
        try:
            yield
        finally:
            if spatializer is not None:
                spatializer.close()
            rope_flow_verification.close()
            rope_flow.close()
            rope_jobs.close()
            activation.close()
            sai_fourier.close()
            sai_body_fourier.close()
            evaluation_packages.close()
            membrane.close()
            controls.close()
            resonators.close()
            relational.close()
            coincidence.close()
            research.close()
            heldout.close()
            multiview_runs.close()
            if exports is not None:
                exports.close()
            if capture is not None:
                capture.close()
            if comparison_exports is not None:
                comparison_exports.close()
            if evaluation is not None:
                evaluation.close()
            if runtime is not None:
                runtime.close()
            if store is None:
                session.close()

    app = FastAPI(title="Laboratorio corporal", version="1", lifespan=lifespan)
    app.state.session_store = session
    app.state.runtime = runtime
    app.state.camera_devices = CameraDevices()
    host_camera = HostCameraControls(lambda: app.state.camera_devices, runtime, capture, perception) if runtime else None

    @app.middleware("http")
    async def local_origin(request: Request, call_next):
        if not _local_request(request.headers):
            return JSONResponse({"error": "local_origin_required"}, status_code=403)
        return await call_next(request)

    @app.exception_handler(RevisionConflict)
    async def conflict(request, exc):
        return JSONResponse({"error": "revision_conflict", "detail": str(exc),
                             "state": session.snapshot()}, status_code=409)

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse({"error": "invalid_configuration", "detail": str(exc)}, status_code=422)

    @app.exception_handler(KeyError)
    async def absent(request, exc):
        return JSONResponse({"error": "not_found"}, status_code=404)

    @app.exception_handler(RequestValidationError)
    async def bad_request(request, exc):
        # Never echo invalid raw NaN values into a JSON response.
        return JSONResponse({"error": "invalid_request", "detail": [
            {"loc": list(e["loc"]), "message": e["msg"]} for e in exc.errors()]}, status_code=422)

    def snapshot():
        state = session.snapshot()
        if runtime is not None:
            state.update(runtime.snapshot())
        return state

    app.include_router(a2ui_router(session, snapshot, spatializer, _local_request, runtime, spatializer_write,
                                  host_camera=host_camera, capture=capture, exports=exports, perception=perception,
                                  recording_storage=recording, shaper_output=shaper_output))

    def current_controls():
        state = snapshot()
        result = controls_state(state)
        result["saved_presets"] = session.preset_choices()
        if host_camera is not None:
            result["host_camera"] = host_camera.projection(state["source"])
        if runtime is not None and state["source"].get("kind") != "camera":
            result["saved_videos"] = runtime.library.saved_choices()
        if runtime is not None:
            result["experience_marks"] = {"count": session.experience_mark_count(),
                                          "target": runtime.experience_mark_target()}
        if runtime is not None and perception is not None:
            result["video_preparation"] = runtime.library.inbox_state()
        if capture is not None:
            result["capture"] = capture.projection(state)
            result["takes"] = capture.recent_takes()
            result["export"] = exports.projection(take["id"] for take in result["takes"])
            result["take_copies"] = recording.projection(result["export"]["id"])
        return result

    @app.get("/api/lab/controls")
    def read_controls():
        return JSONResponse(current_controls(), headers={"Cache-Control": "no-store"})

    @app.post("/api/lab/controls")
    def change_controls(body: ControlCommand):
        try:
            apply_control(session, body, runtime, host_camera=host_camera, capture=capture, exports=exports,
                          perception=perception, recording_storage=recording, shaper_output=shaper_output)
        except RevisionConflict as exc:
            return JSONResponse({"error": "revision_conflict", "detail": str(exc),
                                 "state": current_controls()}, status_code=409)
        return current_controls()

    @app.get("/api/lab/rostro/tuning")
    def read_face_tuning():
        return JSONResponse(session.face_tuning(), headers={"Cache-Control": "no-store"})

    @app.post("/api/lab/rostro/tuning")
    def change_face_tuning(body: SetFaceFundamental):
        try:
            return session.set_face_tuning(body)
        except RevisionConflict as exc:
            return JSONResponse({"error": "revision_conflict", "detail": str(exc),
                                 "state": session.face_tuning()}, status_code=409)

    def output_request(body=None):
        import httpx
        if runtime is None: raise ValueError('Audio output requires the laboratory runtime')
        try: return runtime.audio.output_settings(body)
        except httpx.HTTPStatusError as exc:
            try: detail=exc.response.json().get('detail',str(exc))
            except ValueError: detail=str(exc)
            return JSONResponse({'detail':detail},status_code=exc.response.status_code)
        except httpx.HTTPError as exc:
            return JSONResponse({'detail':str(exc)},status_code=503)

    @app.get('/api/audio/output')
    def audio_output_settings():return output_request()

    @app.post('/api/audio/output')
    def audio_output_apply(body:dict):
        if runtime is None: raise ValueError('Audio output requires the laboratory runtime')
        with runtime._lock:
            if runtime.transport.playing: raise ValueError('Pausá la fuente antes de cambiar salida/buffer de audio')
            return output_request(body)

    def rope_media_path(ident):
        if runtime is None:
            raise ValueError('Video library requires the laboratory runtime')
        return runtime.library.asset_path(ident)

    @app.get('/api/research/r08')
    def rope_revisions():return rope.list()

    @app.post('/api/research/r08/path')
    def rope_path(body:RopePath):
        from .cache import sha256_file
        mask_manifest=rope_masks.artifact(body.mask_id,'manifest.json')
        digest=sha256_file(mask_manifest)
        mask=rope_masks.reverify(body.mask_id,rope_media_path(body.media_id))
        if sha256_file(mask_manifest)!=digest:raise ValueError('Mask changed while preparing path')
        job=rope_paths.start({'mask':mask,'settings':body.settings,'mask_manifest_sha256':digest})
        import json
        result=json.loads(rope_paths.artifact(job['id'],'result.json').read_text())
        return {**result,'run_id':job['id'],'path_manifest_sha256':sha256_file(rope_paths.artifact(job['id'],'manifest.json'))}

    @app.get('/api/research/r08/paths')
    def rope_path_list():return rope_paths.list()

    @app.post('/api/research/r08/paths/{ident}/rebind')
    def rope_path_rebind(ident:str,body:RopeBinding):
        from .cache import sha256_file
        import json
        result=json.loads(rope_paths.artifact(ident,'result.json').read_text())
        media=rope_reader.probe(rope_media_path(body.media_id))
        index=result['frame_index']
        if result['media_sha256']!=media['media_sha256'] or index>=len(media['frame_times_s']) or abs(result['time_s']-media['frame_times_s'][index])>1e-6:raise ValueError('Stored path differs from current source clock')
        rope_paths.artifact(ident,'result.json')
        return {**result,'run_id':ident,'path_manifest_sha256':sha256_file(rope_paths.artifact(ident,'manifest.json'))}

    @app.get('/api/research/r08/paths/{ident}/artifacts/{name}')
    def rope_path_artifact(ident:str,name:str):return FileResponse(rope_paths.artifact(ident,name,historical=True),filename=name)

    @app.get('/api/research/r08/masks')
    def rope_mask_list():return rope_masks.list()

    @app.post('/api/research/r08/masks')
    def rope_mask_save(body:RopeMaskSave):return rope_masks.start(body.request,rope_media_path(body.media_id))

    @app.post('/api/research/r08/masks/{ident}/reverify')
    def rope_mask_reverify(ident:str,body:RopeBinding):return rope_masks.reverify(ident,rope_media_path(body.media_id))

    @app.get('/api/research/r08/masks/{ident}/artifacts/{name}')
    def rope_mask_artifact(ident:str,name:str):return FileResponse(rope_masks.artifact(ident,name),filename=name)

    @app.post('/api/research/r08/mask')
    def rope_mask(body:RopeMask):
        import cv2
        import numpy as np
        from .research.rope_mask import propose
        from .research.rope_process import file_hash
        job=rope_jobs.report(body.read_id)
        if job['kind']!='frame':raise ValueError('Mask requires a completed frame read')
        png=rope_jobs.result(body.read_id)
        path=rope_media_path(body.media_id)
        media=rope_reader.probe(path)
        if media['media_sha256']!=job['media_sha256']:raise ValueError('Mask frame/source mismatch')
        image=cv2.imdecode(np.frombuffer(png,dtype=np.uint8),cv2.IMREAD_COLOR)
        if image is None:raise ValueError('Frame image unavailable')
        if image.shape[:2]!=(media['height_px'],media['width_px']):raise ValueError('Decoded frame dimensions differ from source')
        result=propose(cv2.cvtColor(image,cv2.COLOR_BGR2RGB),body.settings)
        if file_hash(path)!=media['media_sha256']:raise ValueError('Video changed during mask calculation')
        return {**result,'media_sha256':media['media_sha256'],'frame_index':job['frame_index'],
                'time_s':media['frame_times_s'][job['frame_index']]}

    @app.post('/api/research/r08/compare')
    def rope_compare(body:RopeCompare):
        return rope_comparisons.start({'reference':RopeAnnotation.model_validate_json(rope.artifact(body.reference_id,'annotation.json').read_text()),
                        'candidate':RopeAnnotation.model_validate_json(rope.artifact(body.candidate_id,'annotation.json').read_text()),
                        'samples_per_segment':body.samples_per_segment})

    @app.post('/api/research/r09/comparisons')
    def spatial_comparison_start(body:SpatialComparisonSaveRequest):
        if body.sources is not None:raise ValueError('Resolve comparison provenance through conversion IDs')
        return spatial_comparisons.start(body)

    @app.post('/api/research/r09/compare-conversions')
    def spatial_compare_conversions(body:SpatialCompareSelection):
        return spatial_comparisons.from_conversions(spatial_runs,body)

    @app.get('/api/research/r09/comparisons')
    def spatial_comparison_list():return spatial_comparisons.list()

    @app.get('/api/research/r09/comparisons/{ident}/artifacts/{name}')
    def spatial_comparison_artifact(ident:str,name:str):
        return FileResponse(spatial_comparisons.artifact(ident,name),filename=name)

    @app.post('/api/research/r09/clock-fits')
    def spatial_clock_save(body:SpatialClockSaveRequest):return spatial_clock_runs.start(body)

    @app.get('/api/research/r09/clock-fits')
    def spatial_clock_list():return spatial_clock_runs.list()

    @app.get('/api/research/r09/clock-fits/{ident}/artifacts/{name}')
    def spatial_clock_artifact(ident:str,name:str):
        return FileResponse(spatial_clock_runs.artifact(ident,name),filename=name)

    def validate_physiology_binding(body):
        binding = body.evaluation_binding
        if binding is None:
            return
        if evaluation is None:
            raise ValueError('Evaluation runtime required for source binding')
        from .cache import sha256_file
        report = evaluation.report(binding.evaluation_id)
        manifest = evaluation.artifact(binding.evaluation_id, 'manifest.json')
        if sha256_file(manifest) != binding.manifest_sha256:
            raise ValueError('Evaluation manifest changed')
        runs = report['manifest']['runs']
        if binding.run_index >= len(runs):
            raise ValueError('Evaluation run outside inventory')
        source = report['manifest']['request']['sources'][runs[binding.run_index]['source_index']]
        if source['person_id'] != binding.person_slot:
            raise ValueError('Evaluation body slot differs')
        if any(t.start_s < source['start_s'] or t.end_s > source['end_s'] for t in body.trials):
            raise ValueError('Trial outside selected evaluation segment')

    @app.get('/api/research/r13/template')
    def heldout_template(kind: Literal['oscillator','quadratic']='oscillator'):
        return (heldout_nonlinear() if kind=='quadratic' else heldout_synthetic()).model_dump()

    @app.post('/api/research/r13')
    def heldout_start(body: HeldoutRequest):return heldout.start(body)

    @app.get('/api/research/r13')
    def heldout_list():return heldout.list()

    @app.post('/api/research/r13/compare')
    def heldout_compare(body: HeldoutComparisonRequest):return heldout.compare(body)

    @app.post('/api/research/r13/{ident}/cancel')
    def heldout_cancel(ident: str):return heldout.cancel(ident)

    @app.post('/api/research/r13/{ident}/repeat')
    def heldout_repeat(ident: str):return heldout.repeat(ident)

    @app.get('/api/research/r13/{ident}/artifacts/{name}')
    def heldout_artifact(ident: str, name: str):
        return FileResponse(heldout.artifact(ident,name),filename=name)

    @app.post('/api/research/r13/sequence')
    def heldout_sequence(body: SequenceSelection):
        if evaluation is None:raise ValueError('Evaluation runtime required')
        return heldout.freeze(evaluation,body.model_dump())

    @app.post('/api/research/r12/csv/inspect')
    def physiology_csv_inspect(body: PhysiologyCSVRequest):
        result = convert_physiology_csv(body)
        validate_physiology_binding(PhysiologyRequest.model_validate(result['request']))
        return result

    @app.post('/api/research/r12/csv/imports')
    def physiology_csv_save(body: PhysiologyCSVRequest):
        result = convert_physiology_csv(body)
        validate_physiology_binding(PhysiologyRequest.model_validate(result['request']))
        return physiology_csv.start(body)

    @app.get('/api/research/r12/csv/imports')
    def physiology_csv_list():return physiology_csv.list()

    @app.get('/api/research/r12/csv/imports/{ident}/artifacts/{name}')
    def physiology_csv_artifact(ident: str, name: str):
        return FileResponse(physiology_csv.artifact(ident, name), filename=name)

    @app.post('/api/research/r12/clock-sensitivity/inspect')
    def physiology_sensitivity_inspect(body: PhysiologySensitivityRequest):
        validate_physiology_binding(body.measurements)
        return calculate_physiology_sensitivity(body)

    @app.post('/api/research/r12/clock-sensitivity')
    def physiology_sensitivity_save(body: PhysiologySensitivityRequest):
        validate_physiology_binding(body.measurements)
        return physiology_sensitivity.start(body)

    @app.get('/api/research/r12/clock-sensitivity')
    def physiology_sensitivity_list():return physiology_sensitivity.list()

    @app.get('/api/research/r12/clock-sensitivity/{ident}/artifacts/{name}')
    def physiology_sensitivity_artifact(ident: str,name: str):
        return FileResponse(physiology_sensitivity.artifact(ident,name),filename=name)

    @app.post('/api/research/r12/inspect')
    def physiology_inspect(body: PhysiologyRequest):
        validate_physiology_binding(body)
        return calculate_physiology(body)

    @app.post('/api/research/r12/measurements')
    def physiology_save(body: PhysiologyRequest):
        validate_physiology_binding(body)
        return physiology_measurements.start(body)

    @app.get('/api/research/r12/measurements')
    def physiology_list():
        return physiology_measurements.list()

    @app.get('/api/research/r12/measurements/{ident}/artifacts/{name}')
    def physiology_artifact(ident: str, name: str):
        return FileResponse(physiology_measurements.artifact(ident, name), filename=name)

    @app.post('/api/research/r11/observations')
    def neuro_observation_save(body:NeuroStream):return neuro_observations.start(body)

    @app.get('/api/research/r11/observations')
    def neuro_observation_list():return neuro_observations.list()

    @app.get('/api/research/r11/observations/{ident}/artifacts/{name}')
    def neuro_observation_artifact(ident:str,name:str):
        return FileResponse(neuro_observations.artifact(ident,name),filename=name)

    @app.post('/api/research/r11/snr-records')
    def neuro_snr_save(body: NeuroSNRConfig):
        return neuro_snr_records.start(body)

    @app.get('/api/research/r11/snr-records')
    def neuro_snr_list():
        return neuro_snr_records.list()

    @app.get('/api/research/r11/snr-records/{ident}/artifacts/{name}')
    def neuro_snr_artifact(ident: str, name: str):
        return FileResponse(neuro_snr_records.artifact(ident, name), filename=name)

    @app.post('/api/research/r11/synthetic-snr')
    def neuro_synthetic_snr(body:NeuroSNRConfig):return calculate_neuro_snr(body)

    @app.post('/api/research/r11/import-csv')
    def neuro_csv_import(body: NeuroCSVRequest):
        return convert_neuro_csv(body)

    @app.post('/api/research/r11/csv-imports')
    def neuro_csv_save(body: NeuroCSVRequest):
        return neuro_csv_records.start(body)

    @app.get('/api/research/r11/csv-imports')
    def neuro_csv_list():
        return neuro_csv_records.list()

    @app.get('/api/research/r11/csv-imports/{ident}/verification')
    def neuro_csv_verify(ident: str, recompute: bool = False):
        return neuro_csv_records.read(ident, recompute=recompute)

    @app.get('/api/research/r11/csv-imports/{ident}/artifacts/{name}')
    def neuro_csv_artifact(ident: str, name: str):
        return FileResponse(neuro_csv_records.artifact(ident, name), filename=name)

    @app.post('/api/research/r11/inspect')
    def neuro_inspect(body:NeuroStream):return inspect_neuro(body)

    @app.post('/api/research/r10/pair-design-preview')
    def pair_design_preview(body:ExperiencePairDesignRequest):
        return preview_pair_design(experience_responses,body)

    @app.get('/api/research/r10/pair-design-presets')
    def pair_design_preset_list():return pair_design_presets.list()

    @app.post('/api/research/r10/pair-design-presets')
    def pair_design_preset_save(body:PairDesignPreset):return pair_design_presets.save(body)

    @app.get('/api/research/r10/pair-design-presets/{ident}')
    def pair_design_preset_export(ident:str):
        return JSONResponse(pair_design_presets.load(ident).model_dump(),headers={'Content-Disposition':f'attachment; filename="r10-pair-design-{ident}.json"'})

    @app.post('/api/research/r10/pairs')
    def experience_pair_save(body:ExperiencePairSaveRequest):
        return experience_pairs.start(experience_responses,body)

    @app.get('/api/research/r10/pairs')
    def experience_pair_list():return experience_pairs.list()

    @app.get('/api/research/r10/pairs/{ident}/artifacts/{name}')
    def experience_pair_artifact(ident:str,name:str):
        return FileResponse(experience_pairs.artifact(ident,name),filename=name)

    @app.post('/api/research/r10/pairs-preview')
    def experience_pairs_preview(body:ExperiencePairSelection):
        return preview_experience_pairs(experience_responses,body)

    @app.post('/api/research/r10/analyses')
    def experience_analysis_save(body:ExperienceAnalysisSaveRequest):
        return experience_analyses.start(experience_responses,body)

    @app.get('/api/research/r10/analyses')
    def experience_analysis_list():return experience_analyses.list()

    @app.get('/api/research/r10/analyses/{ident}/artifacts/{name}')
    def experience_analysis_artifact(ident:str,name:str):
        return FileResponse(experience_analyses.artifact(ident,name),filename=name)

    @app.post('/api/research/r10/analysis-preview')
    def experience_analysis_preview(body:ExperienceAnalysisSelection):
        return analyze_experience(experience_responses,body)

    @app.post('/api/research/r10/responses')
    def experience_response_save(body:FrozenExperienceResponse):
        return experience_responses.start(experience_protocols,experience_transports,body)

    @app.get('/api/research/r10/responses')
    def experience_response_list():return experience_responses.list()

    @app.get('/api/research/r10/responses/{ident}/artifacts/{name}')
    def experience_response_artifact(ident:str,name:str):
        return FileResponse(experience_responses.artifact(ident,name),filename=name)

    @app.post('/api/research/r10/transports')
    def experience_transport_save(body:ExperienceTrace):
        return experience_transports.start(experience_protocols,body)

    @app.get('/api/research/r10/transports')
    def experience_transport_list():return experience_transports.list()

    @app.get('/api/research/r10/transports/{ident}/artifacts/{name}')
    def experience_transport_artifact(ident:str,name:str):
        return FileResponse(experience_transports.artifact(ident,name),filename=name)

    @app.post('/api/research/r10/r05-preview')
    def experience_source_preview(body:ExperienceSourceSelection):return experience_protocols.preview_r05(resonators,evaluation,body)

    @app.post('/api/research/r10/r05-protocols')
    def experience_source_protocol_save(body:ExperienceSourceSelection):return experience_protocols.from_r05(resonators,evaluation,body)

    @app.post('/api/research/r10/protocols')
    def experience_protocol_save(body:ExperienceSaveRequest):return experience_protocols.start(body)

    @app.get('/api/research/r10/protocols')
    def experience_protocol_list():return experience_protocols.list()

    @app.get('/api/research/r10/protocols/{ident}/trials/{trial_id}/media-info')
    def experience_trial_info(ident:str,trial_id:str):
        return experience_playback(experience_protocols,resonators,evaluation,ident,trial_id)[0]

    @app.get('/api/research/r10/protocols/{ident}/trials/{trial_id}/video')
    def experience_trial_video(ident:str,trial_id:str):
        info,video,_=experience_playback(experience_protocols,resonators,evaluation,ident,trial_id)
        if not info['trial']['video_enabled']:raise ValueError('Video disabled in this trial condition')
        return FileResponse(video)

    @app.get('/api/research/r10/protocols/{ident}/trials/{trial_id}/audio')
    def experience_trial_audio(ident:str,trial_id:str,request:Request):
        from .research.audio_preview import preview_response
        info,_,audio=experience_playback(experience_protocols,resonators,evaluation,ident,trial_id)
        if not info['trial']['audio_enabled']:raise ValueError('Audio disabled in this trial condition')
        return preview_response(audio,gain=info['trial']['preview_gain'],range_header=request.headers.get('range'))

    @app.get('/api/research/r10/protocols/{ident}/artifacts/{name}')
    def experience_protocol_artifact(ident:str,name:str):
        return FileResponse(experience_protocols.artifact(ident,name),filename=name)

    @app.get('/api/research/r10/presets')
    def experience_preset_list():return experience_presets.list()

    @app.post('/api/research/r10/presets')
    def experience_preset_save(body:ExperiencePreset):return experience_presets.save(body)

    @app.get('/api/research/r10/presets/{ident}')
    def experience_preset_export(ident:str):
        return JSONResponse(experience_presets.load(ident).model_dump(),headers={'Content-Disposition':f'attachment; filename="r10-preset-{ident}.json"'})

    @app.post('/api/research/r10/preview')
    def experience_preview(body:ExperienceRequest):return experience_schedule(body)

    @app.post('/api/research/r10/validate-response')
    def experience_response_validation(body:ExperienceResponseRequest):return validate_experience_response(body.protocol,body.response)

    @app.post('/api/research/r09/clock-conversions')
    def spatial_clock_conversion_save(body:SpatialClockConversionSaveRequest):return spatial_runs.from_clock(spatial_clock_runs,body)

    @app.post('/api/research/r09/apply-clock')
    def spatial_clock_apply(body:SpatialClockApplyRequest):return apply_spatial_clock(spatial_clock_runs,body)

    @app.post('/api/research/r09/clock-fit')
    def spatial_clock_fit(body:SpatialClockFitRequest):return fit_spatial_clock(body)

    @app.get('/api/research/r09/comparison-presets')
    def spatial_comparison_preset_list():return spatial_comparison_presets.list()

    @app.post('/api/research/r09/comparison-presets')
    def spatial_comparison_preset_save(body:ComparisonPreset):return spatial_comparison_presets.save(body)

    @app.get('/api/research/r09/comparison-presets/{ident}')
    def spatial_comparison_preset_export(ident:str):
        return JSONResponse(spatial_comparison_presets.load(ident).model_dump(),headers={'Content-Disposition':f'attachment; filename="r09-comparison-{ident}.json"'})

    @app.get('/api/research/r09/view-presets')
    def spatial_preset_list():return spatial_presets.list()

    @app.post('/api/research/r09/view-presets')
    def spatial_preset_save(body:SpatialViewPreset):return spatial_presets.save(body)

    @app.get('/api/research/r09/view-presets/{ident}')
    def spatial_preset_export(ident:str):
        return JSONResponse(spatial_presets.load(ident).model_dump(),headers={'Content-Disposition':f'attachment; filename="r09-view-{ident}.json"'})

    @app.post('/api/research/r09/multiview-conversions')
    def spatial_multiview_conversion(body:MultiviewConversionRequest):return spatial_runs.from_multiview(multiview_runs,body)

    @app.post('/api/research/r09/conversions')
    def spatial_run_start(body:SpatialSaveRequest):
        if body.multiview_origin is not None:raise ValueError('Resolve multiview origin through saved run IDs')
        if body.clock_application is not None:raise ValueError('Resolve clock application through saved IDs')
        if body.tracking_provenance is not None:raise ValueError('Resolve tracking provenance through the library source route')
        return spatial_runs.start(body)

    @app.get('/api/research/r09/conversions')
    def spatial_run_list():return spatial_runs.list()

    @app.get('/api/research/r09/conversions/{ident}/artifacts/{name}')
    def spatial_run_artifact(ident:str,name:str):
        return FileResponse(spatial_runs.artifact(ident,name),filename=name)

    @app.post('/api/research/r09/convert')
    def spatial_convert(body:SpatialAdapterRequest):return convert_spatial(body)

    @app.post('/api/research/r09/multiview/runs')
    def multiview_start(body:MultiviewStartRequest):return multiview_runs.start(body)

    @app.get('/api/research/r09/multiview/runs')
    def multiview_list():return multiview_runs.list()

    @app.get('/api/research/r09/multiview/runs/{ident}')
    def multiview_report(ident:str):return multiview_runs.report(ident)

    @app.post('/api/research/r09/multiview/runs/{ident}/cancel')
    def multiview_cancel(ident:str):return multiview_runs.cancel(ident)

    @app.post('/api/research/r09/multiview/runs/{ident}/repeat')
    def multiview_repeat(ident:str):return multiview_runs.repeat(ident)

    @app.get('/api/research/r09/multiview/runs/{ident}/verification')
    def multiview_verify(ident:str,recompute:bool=False):return multiview_runs.verification(ident,recompute=recompute)

    @app.get('/api/research/r09/multiview/runs/{ident}/artifacts/{name}')
    def multiview_artifact(ident:str,name:str):return FileResponse(multiview_runs.artifact(ident,name),filename=name)

    @app.post('/api/research/r09/multiview')
    def spatial_multiview(body:MultiviewRequest):return triangulate_multiview(body)

    @app.get('/api/research/r09/multiview/example')
    def spatial_multiview_example():return multiview_example()

    @app.post('/api/research/r09/multiview/configuration')
    def spatial_multiview_configuration(body:MultiviewSettings):return body.model_dump()

    @app.post('/api/research/r09/validate')
    def spatial_validate(body:SpatialStream):
        return {'schema_version':1,'line':'R09','stream':body.model_dump(),
                'validation':'contract_only',
                'limits':['Contract validation does not authenticate source, calibration or clock evidence']}

    @app.post('/api/research/r08/flow-paired')
    def rope_flow_paired_start(body:RopeFlowPairedSelection):return rope_flow_paired.start(body)

    @app.get('/api/research/r08/flow-paired')
    def rope_flow_paired_list():return rope_flow_paired.list()

    @app.get('/api/research/r08/flow-paired/{ident}/artifacts/{name}')
    def rope_flow_paired_artifact(ident:str,name:str):
        return FileResponse(rope_flow_paired.artifact(ident,name),filename=name)

    @app.post('/api/research/r08/flow-benchmarks')
    def rope_flow_benchmark_start(body:RopeFlowBenchmarkSelection):
        return rope_flow_benchmarks.start(body)

    @app.get('/api/research/r08/flow-benchmarks')
    def rope_flow_benchmark_list():return rope_flow_benchmarks.list()

    @app.get('/api/research/r08/flow-benchmarks/{ident}/artifacts/{name}')
    def rope_flow_benchmark_artifact(ident:str,name:str):
        return FileResponse(rope_flow_benchmarks.artifact(ident,name),filename=name)

    @app.get('/api/research/r08/flow-presets')
    def rope_flow_preset_list():return rope_flow_presets.list()

    @app.post('/api/research/r08/flow-presets')
    def rope_flow_preset_save(body:RopeFlowPreset):return rope_flow_presets.save(body)

    @app.get('/api/research/r08/flow-presets/{ident}')
    def rope_flow_preset_export(ident:str):
        return JSONResponse(rope_flow_presets.load(ident).model_dump(),headers={'Content-Disposition':f'attachment; filename="rope-flow-{ident}.json"'})

    @app.post('/api/research/r08/flow')
    def rope_flow_start(body:RopeFlowStart):
        return rope_flow.start(rope_media_path(body.media_id),body.request,idempotency_key=body.idempotency_key)

    @app.get('/api/research/r08/flow')
    def rope_flow_list():return rope_flow.list()

    @app.get('/api/research/r08/flow/{ident}')
    def rope_flow_report(ident:str):return rope_flow.report(ident)

    @app.post('/api/research/r08/flow/{ident}/cancel')
    def rope_flow_cancel(ident:str):return rope_flow.cancel(ident)

    @app.post('/api/research/r08/flow/{ident}/reverify')
    def rope_flow_reverify(ident:str,body:RopeBinding):
        return rope_flow_verification.start(ident,rope_media_path(body.media_id))

    @app.get('/api/research/r08/flow-verifications')
    def rope_flow_verification_list(source_run_id:str|None=None):return rope_flow_verification.list(source_run_id)

    @app.get('/api/research/r08/flow-verifications/{ident}/artifacts/{name}')
    def rope_flow_verification_artifact(ident:str,name:str):
        return FileResponse(rope_flow_verification.artifact(ident,name),filename=name)

    @app.get('/api/research/r08/flow-verifications/{ident}')
    def rope_flow_verification_report(ident:str):return rope_flow_verification.report(ident)

    @app.post('/api/research/r08/flow-verifications/{ident}/cancel')
    def rope_flow_verification_cancel(ident:str):return rope_flow_verification.cancel(ident)

    @app.get('/api/research/r08/flow/{ident}/artifacts/{name}')
    def rope_flow_artifact(ident:str,name:str):
        return FileResponse(rope_flow.artifact(ident,name),filename=name)

    @app.get('/api/research/r08/comparisons')
    def rope_comparison_list():return rope_comparisons.list()

    @app.get('/api/research/r08/comparisons/{ident}/artifacts/{name}')
    def rope_comparison_artifact(ident:str,name:str):
        return FileResponse(rope_comparisons.artifact(ident,name),filename=name)

    @app.post('/api/research/r08/reads')
    def rope_read_start(body:RopeRead):
        return rope_jobs.start(rope_media_path(body.media_id),index=body.frame_index,sha256=body.sha256)

    @app.get('/api/research/r08/reads/{ident}')
    def rope_read_report(ident:str):return rope_jobs.report(ident)

    @app.post('/api/research/r08/reads/{ident}/cancel')
    def rope_read_cancel(ident:str):return rope_jobs.cancel(ident)

    @app.get('/api/research/r08/reads/{ident}/result')
    def rope_read_result(ident:str):
        result=rope_jobs.result(ident)
        return Response(result,media_type='image/png',headers={'Cache-Control':'no-store'}) if isinstance(result,bytes) else result

    @app.post('/api/research/r08/probe')
    def rope_probe(body:RopeBinding):
        return rope_reader.probe(rope_media_path(body.media_id))

    @app.get('/api/research/r08/media/{ident}/frames/{index}')
    def rope_frame(ident:str,index:int,sha256:str):
        return Response(rope_reader.frame(rope_media_path(ident),index,sha256),media_type='image/png',headers={'Cache-Control':'no-store'})

    @app.post('/api/research/r08')
    def rope_save(body:RopeSave):
        import json
        from .cache import sha256_file
        for frame in body.annotation.frames:
            for origin in frame.curve_sources:
                manifest=rope_paths.artifact(origin.path_run_id,'manifest.json')
                if sha256_file(manifest)!=origin.path_manifest_sha256:raise ValueError('Curve provenance manifest mismatch')
                result=json.loads(rope_paths.artifact(origin.path_run_id,'result.json').read_text())
                if not result['supported'] or result['media_sha256']!=body.annotation.media_sha256 or result['frame_index']!=frame.frame_index or abs(result['time_s']-frame.time_s)>1e-6:raise ValueError('Curve provenance source/frame mismatch')
                if origin.relation=='exact' and result['points']!=[p.model_dump() for p in frame.visible_segments[origin.segment_index]]:raise ValueError('Edited curve cannot claim exact candidate geometry')
                if sha256_file(manifest)!=origin.path_manifest_sha256:raise ValueError('Curve provenance changed during validation')
        return rope.save(body.annotation,rope_media_path(body.media_id),parent_id=body.parent_id)

    @app.post('/api/research/r08/{ident}/rebind')
    def rope_rebind(ident:str,body:RopeBinding):
        return rope.rebind(ident,rope_media_path(body.media_id))

    @app.get('/api/research/r08/{ident}/artifacts/{name}')
    def rope_artifact(ident:str,name:str):
        return FileResponse(rope.artifact(ident,name),filename=name)

    @app.get("/api/state")
    def state():
        return snapshot()

    @app.get('/api/capture-profiles')
    def capture_profile_list():return session.list_capture_profiles()

    @app.post('/api/capture-profiles/validate')
    def capture_profile_validate(body:CaptureProfile):return body.model_dump()

    @app.post('/api/capture-profiles')
    def capture_profile_save(body:CaptureProfile):return session.save_capture_profile(body)

    @app.get('/api/capture-profiles/{ident}')
    def capture_profile_load(ident:str):
        return JSONResponse(session.load_capture_profile(ident).model_dump(),headers={
            'Content-Disposition':'attachment; filename="capture-profile.json"'})

    @app.get('/api/cameras')
    def cameras():return app.state.camera_devices.snapshot()

    @app.get("/api/captures")
    def captures():
        return {"current":capture.snapshot(), "jobs":capture.list()} if capture else {"current":{"status":"idle"}, "jobs":[]}

    app.state.recording_storage = recording

    @app.get('/api/recording-preferences')
    def recording_preferences():return recording.preferences()

    @app.post('/api/recording-preferences')
    def recording_preferences_save(body:RecordingPreferences):
        if capture and capture.snapshot().get('status') in ('starting','recording','stopping'):
            raise ValueError('Esperá a que termine la toma para cambiar su configuración.')
        if exports and exports.snapshot().get('status')=='rendering':
            raise ValueError('Esperá a que termine el video para cambiar su configuración.')
        return recording.save_preferences(body)

    @app.get('/api/recording-destinations')
    def recording_destinations():return {'destinations':recording.destinations(),'provider':recording.provider()}

    @app.post('/api/recording-destinations/pick')
    def recording_destination_pick(body:RecordingPickRequest):return recording.pick(body.kind)

    @app.post('/api/recording-drive/connect')
    def recording_drive_connect():return recording.connect()

    @app.get('/api/recording-deliveries')
    def recording_deliveries():return recording.list()

    @app.post('/api/capture-exports/{ident}/save')
    def recording_deliver(ident:str,body:RecordingSaveRequest):
        try:return recording.start(ident,body)
        except CopyBusy as exc:raise HTTPException(409,str(exc))

    @app.post('/api/recording-deliveries/{ident}/verify')
    def recording_delivery_verify(ident:str):return recording.verify(ident)

    @app.get('/api/evaluation-profiles')
    def evaluation_profile_list():return session.list_evaluation_profiles()

    @app.post('/api/evaluation-profiles/validate')
    def evaluation_profile_validate(body:EvaluationProfile):return body.model_dump()

    @app.post('/api/evaluation-profiles')
    def evaluation_profile_save(body:EvaluationProfile):return session.save_evaluation_profile(body)

    @app.get('/api/evaluation-profiles/{ident}')
    def evaluation_profile_load(ident:str):
        return JSONResponse(session.load_evaluation_profile(ident).model_dump(),headers={
            'Content-Disposition':'attachment; filename="evaluation-profile.json"'})

    @app.post("/api/captures/start")
    def start_capture(body: CaptureSettings):
        if capture is None: raise ValueError("No hay runtime para capturar")
        return capture.start(body.model_dump())

    @app.post("/api/captures/stop")
    def stop_capture():
        return capture.stop() if capture else {"status":"idle"}

    @app.get("/api/capture-recovery")
    def capture_recovery_state():
        return capture.recovery_snapshot() if capture else {"status":"idle"}

    @app.post("/api/captures/{ident}/recover")
    def capture_recover(ident: str):
        if capture is None: raise ValueError("No hay runtime para recuperar")
        return capture.recover(ident)

    @app.get("/api/capture-exports")
    def capture_export_state():
        return exports.snapshot() if exports else {"status":"idle"}

    @app.get("/api/capture-exports/jobs")
    def capture_export_jobs():
        return exports.list() if exports else []

    @app.get("/api/capture-exports/{ident}/artifacts/{name}")
    def capture_export_artifact(ident: str, name: str):
        if exports is None: raise ValueError("No hay exportaciones")
        path=exports.artifact(ident,name)
        return FileResponse(path,filename=name)

    @app.post("/api/captures/{ident}/export")
    def capture_export(ident: str, body: ExportSettings):
        if exports is None: raise ValueError("No hay runtime para exportar")
        return exports.start(ident, body.model_dump())

    @app.post("/api/capture-exports/cancel")
    def capture_export_cancel():
        return exports.cancel() if exports else {"status":"idle"}

    @app.get("/api/research/r01")
    def research_jobs():return research.list()

    @app.get("/api/research/r01/{ident}/artifacts/{name}")
    def research_artifact(ident: str, name: str):
        return FileResponse(research.artifact(ident,name),filename=name)

    @app.post("/api/research/r01/compare")
    def research_compare(body: R01ComparisonRequest):return research.compare(body.model_dump())

    @app.post("/api/research/r01")
    def research_r01(body: GrassmannSettings):return research.start(body.model_dump())

    @app.post("/api/research/r01/{ident}/cancel")
    def research_cancel(ident: str):return research.cancel(ident)

    @app.post("/api/research/r01/trace")
    def research_body(body: BodyRequest):
        if evaluation is None:raise ValueError('No comparison library available')
        return research.start_body(body.model_dump(),evaluation)

    @app.post("/api/research/r03/compare")
    def coincidence_compare(body: R03ComparisonRequest):return coincidence.compare(body.model_dump())

    @app.get("/api/research/r03")
    def coincidence_jobs():return coincidence.list()

    @app.get("/api/research/r03/{ident}/artifacts/{name}")
    def coincidence_artifact(ident: str, name: str):
        return FileResponse(coincidence.artifact(ident,name),filename=name)

    @app.post("/api/research/r03/{ident}/cancel")
    def coincidence_cancel(ident: str):return coincidence.cancel(ident)

    @app.post("/api/research/r03")
    def coincidence_start(body: CoincidenceRequest):
        if evaluation is None:raise ValueError('No comparison library available')
        # Explicit coverage is never inferred from human button events.
        from .research.temporal_match import compare_events
        compare_events([], [], body.mark_support, [], tolerance_s=body.tolerance_s,
                       mark_offset_s=body.mark_offset_s)
        if body.control_offsets_s:
            from .research.temporal_controls import compare_shifts
            compare_shifts([],[],body.mark_support,[],offsets_s=body.control_offsets_s,
                           tolerance_s=body.tolerance_s,mark_offset_s=body.mark_offset_s)
        if body.timing_half_width_s:
            from .research.temporal_controls import timing_sensitivity
            timing_sensitivity([], [], body.mark_support, [],
                               half_width_s=body.timing_half_width_s,
                               steps_per_side=body.timing_steps_per_side,
                               tolerance_s=body.tolerance_s, mark_offset_s=body.mark_offset_s)
        context={name:getattr(body,name) for name in
                 ('source_id','person_id','session_id','observed_epoch','category')}
        marks=session.marks_snapshot(**context,through_sequence=body.through_sequence)
        verified_marks(marks,**context)
        features=candidate_snapshot(evaluation,body.candidate)
        verify_source_binding(marks,features)
        if features['provenance']['source']['person_id']!=body.person_id:
            raise ValueError('Replay person differs from annotation person')
        request={'feature_sha256':content_hash(features),'context':context,
                 'mark_support':body.mark_support,'tolerance_s':body.tolerance_s,
                 'mark_offset_s':body.mark_offset_s,'control_offsets_s':body.control_offsets_s,
                 'timing_half_width_s':body.timing_half_width_s,
                 'timing_steps_per_side':body.timing_steps_per_side}
        return coincidence.start(request,marks,features)

    @app.get("/api/research/r04")
    def relational_jobs():return relational.list()

    @app.post("/api/research/r04")
    def relational_start(body: RelationalSettings):return relational.start(body.model_dump())

    @app.post("/api/research/r04/trace")
    def relational_trace(body: RelationalBodyRequest):
        if evaluation is None:raise ValueError('No comparison library available')
        return relational.start_body(body.settings,body.selection,evaluation)

    @app.post("/api/research/r04/{ident}/cancel")
    def relational_cancel(ident: str):return relational.cancel(ident)

    @app.get("/api/research/r04/{ident}/artifacts/{name}")
    def relational_artifact(ident: str, name: str):
        return FileResponse(relational.artifact(ident,name),filename=name)

    @app.get("/api/research/r06")
    def activation_jobs():return activation.list()

    @app.get('/api/research/r07')
    def membrane_jobs():return membrane.list()

    @app.get('/api/research/r07-transfer')
    def transfer_jobs():return transfer.list()

    @app.get('/api/research/r07-readout/{ident}/request')
    def readout_replay_request(ident:str):return readouts.replay_request(ident)

    @app.post('/api/research/r07-readout/configuration')
    def readout_configuration(body: ReadoutConfig):
        return body.model_dump()

    @app.get('/api/research/r07-readout/projections/{ident}/label-signals')
    def readout_label_catalog(ident: str):
        if evaluation is None:
            raise ValueError('Local evaluation service required')
        return label_catalog(membrane, evaluation, ident)

    @app.post('/api/research/r07-readout/label')
    def readout_label(body: LabelRequest):
        if evaluation is None:
            raise ValueError('Local evaluation service required')
        return calculate_label(membrane, evaluation, body)

    @app.post('/api/research/r07-readout')
    def readout_start(body: ReadoutRequest):
        return readouts.start(body)

    @app.get('/api/research/r07-readout')
    def readout_jobs():
        return readouts.list()

    @app.get('/api/research/r07-readout/{ident}/verification')
    def readout_verification(ident: str, recompute: bool = False):
        return readouts.verification(ident, recompute=recompute)

    @app.get('/api/research/r07-readout/{ident}/artifacts/{name}')
    def readout_artifact(ident: str, name: str):
        return FileResponse(readouts.artifact(ident, name), filename=name)

    @app.get('/api/research/r07-controls')
    def control_jobs():return controls.list()

    @app.post('/api/research/r07-controls/configuration')
    def control_configuration(body:ControlConfig):return body.model_dump()

    @app.post('/api/research/r07-controls')
    def control_start(body:ControlRequest):return controls.start(body)

    @app.get('/api/research/r07-controls/{ident}')
    def control_report(ident:str):return controls.report(ident)

    @app.get('/api/research/r07-controls/{ident}/verification')
    def control_verification(ident: str, recompute: bool = False):
        return controls.verification(ident, recompute=recompute)

    @app.post('/api/research/r07-controls/{ident}/cancel')
    def control_cancel(ident:str):return controls.cancel(ident)

    @app.get('/api/research/r07-controls/{ident}/artifacts/{name}')
    def control_artifact(ident:str,name:str):
        return FileResponse(controls.artifact(ident,name),filename=name)

    @app.post('/api/research/r07-transfer/configuration')
    def transfer_configuration(body:TransferConfig):return body.model_dump()

    @app.post('/api/research/r07-transfer')
    def transfer_start(body:TransferRequest):return transfer.start(body)

    @app.get('/api/research/r07-transfer/{ident}/artifacts/{name}')
    def transfer_artifact(ident:str,name:str):
        return FileResponse(transfer.artifact(ident,name),filename=name)

    @app.post('/api/research/r07/configuration')
    def membrane_configuration(body:MembraneConfig):return body.model_dump()

    @app.post('/api/research/r07')
    def membrane_start(body:MembraneStart):
        source=resonators.folder(body.source_run_id)
        return membrane.start(source,body.settings.model_dump())

    @app.post('/api/research/r07/from-evaluation')
    def membrane_evaluation_start(body:MembraneEvaluationStart):
        if evaluation is None: raise ValueError('Evaluation service unavailable')
        return membrane.start_evaluation(evaluation,body.evaluation_id,body.run_index,body.settings)

    @app.get('/api/research/r07/{ident}')
    def membrane_report(ident:str):return membrane.report(ident)

    @app.post('/api/research/r07/{ident}/cancel')
    def membrane_cancel(ident:str):return membrane.cancel(ident)

    @app.get('/api/research/r07/{ident}/artifacts/{name}')
    def membrane_artifact(ident:str,name:str):
        return FileResponse(membrane.artifact(ident,name),filename=name)

    @app.get('/api/research/r07/{ident}/listen')
    def membrane_listen(ident:str,request:Request,gain:float=Query(default=1,ge=0,le=10)):
        from .research.audio_preview import preview_response
        return preview_response(membrane.audio_source(ident),gain=gain,range_header=request.headers.get('range'),allow_stereo=True)

    @app.post("/api/research/r06/configuration")
    def activation_configuration(body:ActivationConfig):
        activation_schedules(body.settings)
        return body.model_dump()

    @app.get('/api/research/sai-body-fourier')
    def sai_body_jobs():return sai_body_fourier.list()

    @app.post('/api/research/sai-body-fourier/settings')
    def sai_body_settings(body:BodyFourierSettings):return body.model_dump()

    @app.post('/api/research/sai-body-fourier/prepare')
    def sai_body_prepare(body:BodyFourierRequest):
        if runtime is None:raise ValueError('Tracking library required')
        request,document,support=freeze_body_fourier(runtime.library,body)
        return {'request':request.model_dump(),'provenance':document['provenance'],'preparation':support}

    @app.post('/api/research/sai-body-fourier')
    def sai_body_start(body:BodyFourierRequest):
        if runtime is None:raise ValueError('Tracking library required')
        return sai_body_fourier.start(runtime.library,body)

    @app.post('/api/research/sai-body-fourier/{ident}/cancel')
    def sai_body_cancel(ident:str):return sai_body_fourier.cancel(ident)

    @app.get('/api/research/sai-body-fourier/{ident}/artifacts/{name}')
    def sai_body_artifact(ident:str,name:str):return FileResponse(sai_body_fourier.artifact(ident,name),filename=name)

    @app.get('/api/research/sai-fourier')
    def sai_fourier_jobs(): return sai_fourier.list()

    @app.post('/api/research/sai-fourier')
    def sai_fourier_start(body: FourierSettings): return sai_fourier.start(body)

    @app.get('/api/research/sai-fourier/{ident}')
    def sai_fourier_report(ident: str): return sai_fourier.report(ident)

    @app.post('/api/research/sai-fourier/{ident}/cancel')
    def sai_fourier_cancel(ident: str): return sai_fourier.cancel(ident)

    @app.get('/api/research/sai-fourier/{ident}/artifacts/{name}')
    def sai_fourier_artifact(ident: str, name: str):
        return FileResponse(sai_fourier.artifact(ident, name), filename=name)

    @app.post("/api/research/r06")
    def activation_start(body:ActivationSettings):return activation.start(body.model_dump())

    @app.get("/api/research/r06/{ident}")
    def activation_report(ident:str):return activation.report(ident)

    @app.post("/api/research/r06/{ident}/cancel")
    def activation_cancel(ident:str):return activation.cancel(ident)

    @app.get("/api/research/r06/{ident}/artifacts/{name}")
    def activation_artifact(ident:str,name:str):
        return FileResponse(activation.artifact(ident,name),filename=name)

    @app.get("/api/research/r05")
    def resonator_jobs(): return resonators.list()

    @app.post("/api/research/r05/configuration")
    def resonator_configuration(body: ResonatorConfig):
        if len(body.excitation.voice_weights) != len(body.resonators.ratios):
            raise ValueError('One explicit excitation weight per resonator required')
        if body.mapping is not None and len(body.mapping.voice_weights)!=len(body.resonators.ratios):
            raise ValueError('One mapping weight per carrier required')
        result=body.model_dump()
        if body.mapping is None:result.pop('mapping')
        else:
            from .research.parameter_render import validate_frequency
            validate_frequency(body.resonators,body.mapping)
            result['mapping']=body.mapping.model_dump(exclude_none=True)
        return result

    @app.post("/api/research/r05/projection/configuration")
    def projection_configuration(body: ModelProjectionConfiguration):
        result=body.model_dump()
        if body.playback is None:result.pop('playback')
        return result

    @app.post("/api/research/r05")
    def resonator_start(body: ResonatorRequest):
        if evaluation is None: raise ValueError('No comparison library available')
        candidate = CandidateRequest.model_validate({**body.selection.model_dump(),
            **{name:getattr(body.excitation,name) for name in ('high','low','refractory_s','max_gap_s')}})
        features = candidate_snapshot(evaluation,candidate)
        parameters={name:getattr(body,name).model_dump() for name in ('resonators','excitation','render')}
        if body.mapping is not None:parameters['mapping']=body.mapping.model_dump(exclude_none=True)
        return resonators.start(parameters,features)

    @app.post("/api/research/r05/{ident}/cancel")
    def resonator_cancel(ident: str): return resonators.cancel(ident)

    @app.get("/api/research/r05/{ident}/artifacts/{name}")
    def resonator_artifact(ident: str,name: str):
        return FileResponse(resonators.artifact(ident,name),filename=name)

    @app.post("/api/research/r05/{ident}/projection")
    def resonator_projection(ident: str,body: ModelProjectionRequest):
        return resonators.projection(ident,body)

    @app.get("/api/research/r05/{ident}/listen/{arm}")
    def resonator_listen(ident: str,arm: Literal['single','excited','mapped'],request: Request,
                        gain: float=Query(default=1,ge=0,le=10,allow_inf_nan=False)):
        from .research.audio_preview import preview_response
        name='sum.wav' if arm=='single' else f'{arm}-sum.wav'
        path=resonators.artifact(ident,name)
        return preview_response(path,gain=gain,range_header=request.headers.get('range'))

    def resolve_resonator_source(ident):
        if evaluation is None:raise ValueError('No comparison library available')
        import json
        from .research.source_binding import source_binding
        document=json.loads(resonators.artifact(ident,'input.json').read_text())
        return source_binding(evaluation,document)

    @app.get("/api/research/r05/{ident}/source-pose")
    def resonator_source_pose(ident: str):
        if evaluation is None:raise ValueError('No comparison library available')
        import json
        from .research.source_binding import source_pose
        document=json.loads(resonators.artifact(ident,'input.json').read_text())
        return source_pose(evaluation,document)

    @app.get("/api/research/r05/{ident}/source-info")
    def resonator_source_info(ident: str):return resolve_resonator_source(ident)[1]

    @app.get("/api/research/r05/{ident}/source")
    def resonator_source_file(ident: str):return FileResponse(resolve_resonator_source(ident)[0])

    @app.get("/api/schemas")
    def schemas():
        return {c.__name__: c.model_json_schema() for c in PERSISTED_CONTRACTS}

    @app.put("/api/configuration")
    def configure(body: ConfigurationRequest):
        return session.edit(body.preset, body.expected_revision)

    @app.post("/api/undo")
    def undo(body: RevisionRequest):
        return session.history(body.expected_revision)

    @app.post("/api/redo")
    def redo(body: RevisionRequest):
        return session.history(body.expected_revision, redo=True)

    @app.post("/api/macros/{macro_id}")
    def macro(macro_id: str, body: MacroRequest):
        return session.apply_macro(macro_id, body.value, body.expected_revision)

    @app.get("/api/presets")
    def presets():
        return session.list_presets()

    @app.post("/api/presets")
    def save_preset(body: Preset, overwrite: bool = False):
        return runtime.save_preset(body, overwrite=overwrite) if runtime else session.save(body, overwrite=overwrite)

    @app.get("/api/presets/{preset_id}")
    def export_preset(preset_id: str):
        return session.load(preset_id).model_dump()

    @app.post("/api/presets/{preset_id}/apply")
    def apply_preset(preset_id: str, body: PresetApplyRequest):
        preset = session.load(preset_id)
        if runtime:
            return runtime.apply_preset(preset, body.expected_revision, body.calibration_policy)
        return session.edit(preset, body.expected_revision, reason="preset_apply")

    @app.get("/api/source-preferences")
    def source_preferences():
        return session.source_preferences()

    @app.post("/api/source-preferences")
    def set_source_preferences(body: SourcePreferencesRequest):
        return session.set_source_preferences(body.model_dump())

    @app.get("/api/calibrations")
    def calibrations():
        return session.calibrations()

    @app.get("/api/events")
    def events():
        return session.events()

    @app.get("/api/marks/snapshot")
    def marks_snapshot(source_id: str | None = None, person_id: str | None = None,
                       start_s: float | None = None, end_s: float | None = None, category: str | None = None,
                       session_id: str | None = None, observed_epoch: int | None = None, through_sequence: int | None = None):
        return JSONResponse(session.marks_snapshot(source_id=source_id,person_id=person_id,start_s=start_s,end_s=end_s,category=category,session_id=session_id,observed_epoch=observed_epoch,through_sequence=through_sequence),headers={"Content-Disposition":'attachment; filename="movement-marks.json"'})

    @app.post("/api/marks")
    def mark(body: MarkRequest):
        (runtime.mark if runtime is not None and hasattr(runtime,"mark") else session.mark)(body.text, category=body.category)
        return {"ok": True}

    if runtime is not None:
        @app.post('/api/evaluations/{ident}/package-preview')
        def evaluation_package_preview(ident: str, body: PackageSelection):
            return package_preview(evaluation,ident,body)

        @app.post('/api/evaluations/{ident}/packages')
        def evaluation_package_start(ident: str, body: PackageCreateRequest):
            return evaluation_packages.start(evaluation,ident,body)

        @app.get('/api/evaluation-packages')
        def evaluation_package_list():return evaluation_packages.list()

        @app.post('/api/evaluation-packages/{ident}/cancel')
        def evaluation_package_cancel(ident: str):return evaluation_packages.cancel(ident)

        @app.get('/api/evaluation-packages/{ident}/artifacts/{name}')
        def evaluation_package_artifact(ident: str, name: str):
            return FileResponse(evaluation_packages.artifact(ident,name),filename=name)

        @app.post("/api/evaluations/{ident}/exports/{run_index}")
        def export_comparison(ident: str, run_index: int, body: ComparisonExportSettings):
            return comparison_exports.start(ident, run_index, body)

        @app.get("/api/comparison-exports")
        def comparison_export_list():
            return comparison_exports.list()

        @app.get("/api/comparison-exports/{ident}")
        def comparison_export_status(ident: str):
            return comparison_exports.snapshot(ident)

        @app.post("/api/comparison-exports/{ident}/cancel")
        def comparison_export_cancel(ident: str):
            return comparison_exports.cancel(ident)

        @app.get("/api/comparison-exports/{ident}/artifacts/{filename}")
        def comparison_export_artifact(ident: str, filename: str):
            path = comparison_exports.artifact(ident, filename)
            return FileResponse(path, filename=filename)

        @app.post("/api/evaluations")
        def start_evaluation(body: EvaluationRequest):
            return evaluation.start(body.preset_ids, [s.model_dump() for s in body.segments],
                                    control_hz=body.control_hz, preroll_s=body.preroll_s, pcm=body.pcm.model_dump(),
                                    max_runs_per_invocation=body.max_runs_per_invocation)

        @app.get("/api/evaluations")
        def list_evaluations():
            return [evaluation.snapshot(i) for i in list(evaluation.jobs)]

        @app.get("/api/evaluations/{ident}")
        def evaluation_status(ident: str):
            return evaluation.snapshot(ident)

        @app.post("/api/evaluations/{ident}/cancel")
        def cancel_evaluation(ident: str):
            return evaluation.cancel(ident)

        @app.post("/api/evaluations/{ident}/resume")
        def resume_evaluation(ident: str, body: EvaluationResumeRequest):
            return evaluation.resume(ident, max_runs=body.max_runs)

        @app.post("/api/evaluations/{ident}/repeat")
        def repeat_evaluation(ident: str):
            return evaluation.repeat(ident)

        @app.get("/api/evaluations/{ident}/artifacts/{filename}")
        def evaluation_artifact(ident: str, filename: str):
            path = evaluation.artifact(ident, filename)
            return FileResponse(path, filename=filename,
                media_type="audio/wav" if path.suffix == ".wav" else "application/json" if path.suffix=='.json' else "application/x-ndjson")

        @app.get("/api/evaluations/{ident}/sources/{source_index}")
        def evaluation_source(ident: str, source_index: int):
            return FileResponse(evaluation.source_file(ident, source_index))

        @app.get("/api/evaluations/{ident}/report")
        def evaluation_report(ident: str):
            return evaluation.report(ident)

        @app.get("/api/environment")
        def environment():
            return {"perception":perception.model_dump() if perception else None}

        @app.get("/api/signals")
        def signals():
            from .routing import signal_catalog
            return signal_catalog()

        @app.get("/api/algorithms")
        def algorithms():
            from .registry import algorithm_descriptors
            return [descriptor.model_dump() for descriptor in algorithm_descriptors()]

        @app.get("/api/media")
        def media():
            return runtime.library.list_assets()

        @app.post("/api/sources/video")
        def open_video(body: VideoRequest):
            return runtime.open_video(body.path, body.perception, body.force)

        browser_video_slot = asyncio.Lock()

        @app.post("/api/a2ui/harmocap/staged-video", status_code=201)
        async def stage_browser_video(request: Request, name: str,
                                      session_id: Annotated[str, Query(min_length=1, max_length=128)],
                                      source_revision: Annotated[int, Query(ge=0)]):
            from .media import INBOX_FILE_LIMIT

            def check_session():
                if session_id != session.state.session_id or source_revision != runtime.source_revision:
                    raise RevisionConflict("Cambió la fuente del laboratorio.")
                if runtime.kind == "camera" or (capture is not None and capture.recording_active()):
                    raise RevisionConflict("Terminá la captura antes de cargar un video.")

            if (request.headers.get("content-type") != "application/octet-stream"
                    or request.headers.get("x-harmocap-upload") != "stage-video-v1"):
                raise HTTPException(415, "Usá el cargador de video del laboratorio.")
            try:
                length = int(request.headers.get("content-length", ""))
            except ValueError as exc:
                raise HTTPException(411, "No se conoce el tamaño del video.") from exc
            if not 0 < length <= INBOX_FILE_LIMIT:
                raise HTTPException(413, "Elegí un video de hasta 512 MiB.")
            if perception is None:
                raise HTTPException(403, "Este equipo no tiene seguimiento de video habilitado.")
            if browser_video_slot.locked():
                raise HTTPException(409, "Ya hay una carga de video en curso.")
            async with browser_video_slot:
                check_session()
                destination = runtime.library.browser_upload_target(name, length)
                with NamedTemporaryFile(dir=destination.parent, prefix=".incoming-", delete=False) as output:
                    temporary = Path(output.name)
                    try:
                        async def copy_video():
                            size = 0
                            async for chunk in request.stream():
                                size += len(chunk)
                                if size > length:
                                    raise HTTPException(413, "El video supera el tamaño declarado.")
                                await asyncio.to_thread(output.write, chunk)
                            return size

                        if await asyncio.wait_for(copy_video(), timeout=180) != length:
                            raise HTTPException(400, "La carga del video quedó incompleta.")
                        output.close()
                        check_session()
                        runtime.publish_browser_video(temporary, destination, source_revision=source_revision)
                    except asyncio.TimeoutError as exc:
                        raise HTTPException(408, "La carga del video tardó demasiado.") from exc
                    except OSError as exc:
                        raise HTTPException(503, "No se pudo guardar el video en este equipo.") from exc
                    finally:
                        temporary.unlink(missing_ok=True)
                return {"status": "staged"}

        @app.post("/api/sources/upload")
        async def upload_video(file: UploadFile = File(...), perception_json: str = Form(...)):
            from uuid import uuid4
            settings = PerceptionSettings.model_validate_json(perception_json)
            suffix = Path(file.filename or "").suffix.lower()
            if suffix not in {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}:
                raise ValueError("choose a video file")
            uploads = data_dir / "uploads"
            uploads.mkdir(parents=True, exist_ok=True)
            path = uploads / (uuid4().hex + suffix)
            try:
                size = 0
                with path.open("xb") as output:
                    while chunk := await file.read(1024*1024):
                        size += len(chunk)
                        if size > 16*1024**3:
                            raise ValueError("upload exceeds 16 GiB; open the local path instead")
                        await asyncio.to_thread(output.write, chunk)
                return runtime.open_video(path, settings)
            except Exception:
                path.unlink(missing_ok=True)
                raise
            finally:
                await file.close()

        @app.post("/api/sources/camera")
        def open_camera(body: CameraRequest):
            return host_camera.start(body.device_id, body.index, body.perception)

        @app.post("/api/sources/close")
        def close_source():
            host_camera.stop()
            return snapshot()

        @app.post('/api/research/r09/source-conversions')
        def spatial_source_conversion(body:SpatialSourceSaveRequest):
            return spatial_runs.from_source(runtime.library,body)

        @app.get('/api/research/r09/sources')
        def spatial_sources():return runtime.library.spatial_sources()

        @app.post('/api/research/r09/source')
        def spatial_source(body:SpatialSourceRequest):
            return spatial_from_library(runtime.library,body)

        @app.post("/api/media/{job_id}/retry-cpu")
        def retry_cpu(job_id: str):
            return runtime.retry_cpu(job_id)

        @app.get("/api/media/{job_id}/quality")
        def media_quality(job_id: str, start_s: float = 0., end_s: float | None = None,
                          person_id: str | None = None):
            import math
            if not math.isfinite(start_s) or (end_s is not None and not math.isfinite(end_s)):
                raise ValueError("Los tiempos deben ser finitos")
            return runtime.library.quality_report(job_id, start_s, end_s, person_id)

        @app.get("/api/media/{job_id}/file")
        def video_file(job_id: str):
            return FileResponse(runtime.library.path(job_id))

        @app.post("/api/media/{job_id}/cancel")
        def cancel_video(job_id: str):
            return runtime.library.cancel(job_id)

        @app.get("/api/camera/preview")
        def camera_preview():
            import base64
            jpeg = runtime.camera.jpeg
            return Response(base64.b64decode(jpeg) if jpeg else b"", media_type="image/jpeg",
                            status_code=200 if jpeg else 204, headers={"Cache-Control":"no-store"})

        @app.post("/api/transport")
        def transport(body: TransportRequest):
            return runtime.control(**body.model_dump())

        @app.post("/api/person")
        def person(body: PersonRequest):
            runtime.select_person(body.person_id)
            return snapshot()

        @app.post("/api/calibrate")
        def calibrate(body: CalibrationRequest):
            return runtime.calibrate(body.reuse_id)

    @app.websocket("/ws")
    async def live(websocket: WebSocket):
        if not _local_request(websocket.headers):
            await websocket.close(code=1008)
            return
        await websocket.accept()
        try:
            while True:
                # No event backlog. Each client reads the latest complete snapshot.
                await asyncio.wait_for(websocket.send_json(snapshot()), timeout=2)
                await asyncio.sleep(1 / 30)
        except (WebSocketDisconnect, RuntimeError, OSError, asyncio.TimeoutError):
            pass

    if ui_dir is not None and (ui_dir / "index.html").is_file():
        app.mount("/", LaboratoryUIFiles(directory=ui_dir, html=True), name="laboratory-ui")
    return app
