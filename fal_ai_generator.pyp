"""
fal.ai 3D Generator Plugin for Cinema 4D
Generates 3D models using fal.ai's Hunyuan3D V3 API.

Supports:
- Text-to-3D generation
- Image-to-3D generation (with optional multi-view images)
"""

import c4d
from c4d import gui, plugins, threading, documents
import os
import sys
import tempfile
import time
from typing import Optional, List

# Add plugin directory to path for imports
PLUGIN_DIR = os.path.dirname(__file__)
if PLUGIN_DIR not in sys.path:
    sys.path.insert(0, PLUGIN_DIR)

# Import fal API module
from fal_api import (
    FalApi, FalApiError, GenerationOptions, GenerationResult,
    GenerateType, PolygonType,
    ENDPOINT_TEXT_TO_3D, ENDPOINT_IMAGE_TO_3D,
    download_file, extract_textures_from_glb,
)

# Plugin ID - Get your own from https://plugincafe.maxon.net/
# Using a placeholder ID for development
PLUGIN_ID = 1062489  # Replace with your registered Plugin ID

# Dialog element IDs
DLG_FAL_GENERATOR = 10000

# Tab Group
TAB_MAIN = 10100
TAB_TEXT_TO_3D = 10101
TAB_IMAGE_TO_3D = 10102

# Text to 3D Tab Elements
GROUP_TEXT_INPUT = 10200
STATIC_PROMPT_LABEL = 10201
EDIT_PROMPT = 10202

# Image to 3D Tab Elements
GROUP_IMAGE_INPUT = 10300
STATIC_IMAGE_LABEL = 10301
EDIT_IMAGE_PATH = 10302
BTN_BROWSE_IMAGE = 10303

# Generation Options Group
GROUP_OPTIONS = 10400
STATIC_FACE_COUNT_LABEL = 10401
SLIDER_FACE_COUNT = 10402
EDIT_FACE_COUNT = 10403
STATIC_GENERATE_TYPE_LABEL = 10404
COMBO_GENERATE_TYPE = 10405
CHK_ENABLE_PBR = 10406
STATIC_POLYGON_TYPE_LABEL = 10407
COMBO_POLYGON_TYPE = 10408

# API Settings Group
GROUP_API_SETTINGS = 10500
STATIC_API_KEY_LABEL = 10501
EDIT_API_KEY = 10502

# Action Buttons
GROUP_BUTTONS = 10600
BTN_GENERATE = 10601
BTN_CANCEL = 10602
BTN_INSTALL_SDK = 10603
BTN_CONVERT_TEXTURES = 10604

# Status Area
GROUP_STATUS = 10700
STATIC_STATUS_LABEL = 10701
STATIC_STATUS_TEXT = 10702
PROGRESS_BAR = 10703

# Multi-view Options
GROUP_MULTI_VIEW = 10800
CHK_USE_MULTI_VIEW = 10801
STATIC_BACK_IMAGE_LABEL = 10802
EDIT_BACK_IMAGE_PATH = 10803
BTN_BROWSE_BACK_IMAGE = 10804
STATIC_LEFT_IMAGE_LABEL = 10805
EDIT_LEFT_IMAGE_PATH = 10806
BTN_BROWSE_LEFT_IMAGE = 10807
STATIC_RIGHT_IMAGE_LABEL = 10808
EDIT_RIGHT_IMAGE_PATH = 10809
BTN_BROWSE_RIGHT_IMAGE = 10810

# Preferences IDs
PREF_API_KEY = 11000
PREF_FACE_COUNT = 11001
PREF_GENERATE_TYPE = 11002
PREF_ENABLE_PBR = 11003
PREF_POLYGON_TYPE = 11004

# Special Event Messages
MSG_UPDATE_STATUS = 12000
MSG_GENERATION_COMPLETE = 12001
MSG_GENERATION_ERROR = 12002
MSG_UPDATE_PROGRESS = 12003

# Face count limits
FACE_COUNT_MIN = 40000
FACE_COUNT_MAX = 1500000
FACE_COUNT_DEFAULT = 500000


class GenerationThread(threading.C4DThread):
    """
    Background thread for handling fal.ai API generation requests.
    Uses C4DThread to ensure proper integration with Cinema 4D.
    """
    
    def __init__(self, dialog: "FalGeneratorDialog", generation_id: int = 0):
        super().__init__()
        self.dialog = dialog
        self.generation_id = generation_id  # Unique ID to track this generation
        self.api: Optional[FalApi] = None
        self.mode: str = "text"  # "text" or "image"
        self.prompt: str = ""
        self.image_path: str = ""
        self.back_image_path: str = ""
        self.left_image_path: str = ""
        self.right_image_path: str = ""
        self.options: Optional[GenerationOptions] = None
        self.result: Optional[GenerationResult] = None
        self.error_message: str = ""
        self.glb_path: str = ""
        self._cancel_requested = False
    
    def setup(
        self,
        api: FalApi,
        mode: str,
        prompt: str = "",
        image_path: str = "",
        back_image_path: str = "",
        left_image_path: str = "",
        right_image_path: str = "",
        options: Optional[GenerationOptions] = None,
    ) -> None:
        """Setup generation parameters before starting thread"""
        self.api = api
        self.mode = mode
        self.prompt = prompt
        self.image_path = image_path
        self.back_image_path = back_image_path
        self.left_image_path = left_image_path
        self.right_image_path = right_image_path
        self.options = options or GenerationOptions()
        self.result = None
        self.error_message = ""
        self.glb_path = ""
        self._cancel_requested = False
        self._finished = False  # Flag to indicate Main() has completed
    
    def request_cancel(self) -> None:
        """Request cancellation of the generation"""
        self._cancel_requested = True
    
    def _update_status(self, message: str) -> None:
        """Send status update to dialog via special event"""
        self.dialog.thread_status = message
        c4d.SpecialEventAdd(PLUGIN_ID, MSG_UPDATE_STATUS)
    
    def _update_progress(self, progress: float) -> None:
        """Send progress update to dialog"""
        self.dialog.thread_progress = progress
        c4d.SpecialEventAdd(PLUGIN_ID, MSG_UPDATE_PROGRESS)
    
    def Main(self) -> None:
        """Main thread execution - handles the full generation workflow"""
        try:
            self._update_status("Starting generation...")
            self._update_progress(0.0)
            
            # Check for cancellation
            if self._cancel_requested or self.TestBreak():
                self._update_status("Cancelled")
                return
            
            # Upload image if needed (for image-to-3D mode)
            image_url = ""
            back_url = ""
            left_url = ""
            right_url = ""
            
            if self.mode == "image":
                self._update_status("Uploading image...")
                self._update_progress(0.05)
                
                try:
                    image_url = self.api.upload_image(self.image_path)
                    
                    if self.back_image_path:
                        back_url = self.api.upload_image(self.back_image_path)
                    if self.left_image_path:
                        left_url = self.api.upload_image(self.left_image_path)
                    if self.right_image_path:
                        right_url = self.api.upload_image(self.right_image_path)
                        
                except FalApiError as e:
                    self.error_message = f"Failed to upload image: {e}"
                    c4d.SpecialEventAdd(PLUGIN_ID, MSG_GENERATION_ERROR)
                    return
            
            if self._cancel_requested or self.TestBreak():
                self._update_status("Cancelled")
                return
            
            # Submit generation request
            self._update_status("Submitting to fal.ai...")
            self._update_progress(0.1)
            
            try:
                if self.mode == "text":
                    request_id = self.api.submit_text_to_3d(self.prompt, self.options)
                    endpoint = ENDPOINT_TEXT_TO_3D
                else:
                    request_id = self.api.submit_image_to_3d(
                        image_url, 
                        self.options,
                        back_image_url=back_url if back_url else None,
                        left_image_url=left_url if left_url else None,
                        right_image_url=right_url if right_url else None,
                    )
                    endpoint = ENDPOINT_IMAGE_TO_3D
                
                print(f"[fal.ai] Request submitted. ID: {request_id}")
                    
            except FalApiError as e:
                self.error_message = f"Failed to submit request: {e}"
                print(f"[fal.ai] Submit error: {e}")
                c4d.SpecialEventAdd(PLUGIN_ID, MSG_GENERATION_ERROR)
                return
            
            # Poll for completion
            self._update_status("Waiting for generation...")
            poll_interval = 3.0  # seconds
            progress = 0.15
            poll_count = 0
            max_polls = 2400  # Max 2 hours of polling (2400 * 3s = 7200s = 2h)
            
            while poll_count < max_polls:
                poll_count += 1
                
                if self._cancel_requested or self.TestBreak():
                    self._update_status("Cancelled")
                    return
                
                try:
                    status = self.api.check_status(endpoint, request_id)
                    status_str = status.get("status", "UNKNOWN")
                    
                    print(f"[fal.ai] Poll #{poll_count}: status = {status_str}")
                    
                    # Update status with logs if available
                    logs = status.get("logs", [])
                    if logs:
                        last_log = logs[-1] if logs else ""
                        self._update_status(f"Generating: {last_log[:50]}...")
                    else:
                        self._update_status(f"Status: {status_str} (poll {poll_count})")
                    
                    # Animate progress during generation
                    if status_str in ("IN_PROGRESS", "IN_QUEUE"):
                        progress = min(0.8, progress + 0.02)
                        self._update_progress(progress)
                    
                    # Check if completed
                    if status_str == "COMPLETED":
                        print(f"[fal.ai] Generation completed!")
                        break
                    elif status_str in ("FAILED", "ERROR"):
                        self.error_message = f"Generation failed: {status_str}"
                        print(f"[fal.ai] Generation failed: {status_str}")
                        c4d.SpecialEventAdd(PLUGIN_ID, MSG_GENERATION_ERROR)
                        return
                        
                except FalApiError as e:
                    # Don't fail immediately on status check errors, retry
                    print(f"[fal.ai] Status check error (will retry): {e}")
                    self._update_status(f"Checking... (retry {poll_count})")
                
                # Wait before next poll
                time.sleep(poll_interval)
            
            # If we exited the loop without completing
            if poll_count >= max_polls:
                self.error_message = "Generation timed out"
                c4d.SpecialEventAdd(PLUGIN_ID, MSG_GENERATION_ERROR)
                return
            
            # Get result
            self._update_status("Retrieving result...")
            self._update_progress(0.85)
            
            try:
                print(f"[fal.ai] Calling get_result...")
                self.result = self.api.get_result(endpoint, request_id)
                print(f"[fal.ai] Result retrieved. GLB URL: {self.result.glb_url}")
            except FalApiError as e:
                self.error_message = f"Failed to get result: {e}"
                print(f"[fal.ai] Result FalApiError: {e}")
                c4d.SpecialEventAdd(PLUGIN_ID, MSG_GENERATION_ERROR)
                return
            except Exception as e:
                self.error_message = f"Unexpected error getting result: {e}"
                print(f"[fal.ai] Result unexpected error: {type(e).__name__}: {e}")
                import traceback
                traceback.print_exc()
                c4d.SpecialEventAdd(PLUGIN_ID, MSG_GENERATION_ERROR)
                return
            
            if self._cancel_requested or self.TestBreak():
                self._update_status("Cancelled")
                return
            
            # Download 3D model file (prefer GLB, fallback to OBJ)
            self._update_status("Downloading 3D model...")
            self._update_progress(0.9)
            
            # Try GLB first (has textures embedded), then OBJ
            download_url = self.result.glb_url or self.result.obj_url
            
            if download_url:
                try:
                    print(f"[fal.ai] Downloading from: {download_url}")
                    self.glb_path = download_file(download_url)
                    print(f"[fal.ai] Downloaded to: {self.glb_path}")
                except FalApiError as e:
                    self.error_message = f"Failed to download model: {e}"
                    print(f"[fal.ai] Download FalApiError: {e}")
                    self._finished = True
                    c4d.SpecialEventAdd(PLUGIN_ID, MSG_GENERATION_ERROR)
                    return
                except Exception as e:
                    self.error_message = f"Download failed: {e}"
                    print(f"[fal.ai] Download Exception: {type(e).__name__}: {e}")
                    import traceback
                    traceback.print_exc()
                    self._finished = True
                    c4d.SpecialEventAdd(PLUGIN_ID, MSG_GENERATION_ERROR)
                    return
            else:
                self.error_message = "No 3D model file in result"
                print(f"[fal.ai] No model URL in result!")
                c4d.SpecialEventAdd(PLUGIN_ID, MSG_GENERATION_ERROR)
                return
            
            # Success - notify dialog
            self._update_status("Complete!")
            self._update_progress(1.0)
            self._finished = True  # Mark as finished BEFORE sending event
            print(f"[fal.ai] Sending completion event... (glb_path={self.glb_path})")
            c4d.SpecialEventAdd(PLUGIN_ID, MSG_GENERATION_COMPLETE)
            
        except Exception as e:
            self.error_message = f"Unexpected error: {e}"
            self._finished = True  # Mark as finished on error too
            c4d.SpecialEventAdd(PLUGIN_ID, MSG_GENERATION_ERROR)


class FalGeneratorDialog(gui.GeDialog):
    """
    Main dialog for the fal.ai 3D Generator plugin.
    Provides tabbed interface for text-to-3D and image-to-3D generation.
    """
    
    def __init__(self):
        super().__init__()
        self.api = FalApi()
        # Support multiple parallel generations
        self.generation_threads: List[GenerationThread] = []
        self.generation_thread: Optional[GenerationThread] = None  # Keep for compatibility
        self.thread_status: str = "Ready"
        self.thread_progress: float = 0.0
        self.current_tab = TAB_TEXT_TO_3D
        self._last_glb_path: str = ""  # Store last imported GLB for texture conversion
        self._current_generation_id: int = 0  # Track generation count
        self._active_generations: int = 0  # Count of active generations
    
    def CreateLayout(self) -> bool:
        """Create the dialog layout"""
        self.SetTitle("fal.ai 3D Generator")
        
        # Main group
        if self.GroupBegin(0, c4d.BFH_SCALEFIT | c4d.BFV_SCALEFIT, 1, 0, ""):
            self.GroupBorderSpace(10, 10, 10, 10)
            
            # Tab group
            if self.TabGroupBegin(TAB_MAIN, c4d.BFH_SCALEFIT | c4d.BFV_SCALEFIT):
                
                # === Text to 3D Tab ===
                if self.GroupBegin(TAB_TEXT_TO_3D, c4d.BFH_SCALEFIT | c4d.BFV_SCALEFIT, 1, 0, "Text to 3D"):
                    self.GroupBorderSpace(5, 5, 5, 5)
                    
                    # Prompt input
                    self.AddStaticText(STATIC_PROMPT_LABEL, c4d.BFH_LEFT, name="Prompt (describe the 3D object):")
                    self.AddMultiLineEditText(
                        EDIT_PROMPT, 
                        c4d.BFH_SCALEFIT | c4d.BFV_SCALEFIT,
                        initw=400, inith=100,
                        style=c4d.DR_MULTILINE_WORDWRAP
                    )
                    
                    self.GroupEnd()
                
                # === Image to 3D Tab ===
                if self.GroupBegin(TAB_IMAGE_TO_3D, c4d.BFH_SCALEFIT | c4d.BFV_TOP, 1, 0, "Image to 3D"):
                    self.GroupBorderSpace(5, 5, 5, 5)
                    
                    # Main image input
                    if self.GroupBegin(GROUP_IMAGE_INPUT, c4d.BFH_SCALEFIT, 3, 0, ""):
                        self.AddStaticText(STATIC_IMAGE_LABEL, c4d.BFH_LEFT, initw=80, name="Image:")
                        self.AddEditText(EDIT_IMAGE_PATH, c4d.BFH_SCALEFIT, initw=250)
                        self.AddButton(BTN_BROWSE_IMAGE, c4d.BFH_RIGHT, initw=80, name="Browse...")
                        self.GroupEnd()
                    
                    # Multi-view checkbox
                    self.AddCheckbox(CHK_USE_MULTI_VIEW, c4d.BFH_LEFT, initw=0, inith=0, name="Use additional view images (optional)")
                    
                    # Multi-view images group
                    if self.GroupBegin(GROUP_MULTI_VIEW, c4d.BFH_SCALEFIT, 3, 0, ""):
                        # Back view
                        self.AddStaticText(STATIC_BACK_IMAGE_LABEL, c4d.BFH_LEFT, initw=80, name="Back:")
                        self.AddEditText(EDIT_BACK_IMAGE_PATH, c4d.BFH_SCALEFIT, initw=250)
                        self.AddButton(BTN_BROWSE_BACK_IMAGE, c4d.BFH_RIGHT, initw=80, name="Browse...")
                        
                        # Left view
                        self.AddStaticText(STATIC_LEFT_IMAGE_LABEL, c4d.BFH_LEFT, initw=80, name="Left:")
                        self.AddEditText(EDIT_LEFT_IMAGE_PATH, c4d.BFH_SCALEFIT, initw=250)
                        self.AddButton(BTN_BROWSE_LEFT_IMAGE, c4d.BFH_RIGHT, initw=80, name="Browse...")
                        
                        # Right view
                        self.AddStaticText(STATIC_RIGHT_IMAGE_LABEL, c4d.BFH_LEFT, initw=80, name="Right:")
                        self.AddEditText(EDIT_RIGHT_IMAGE_PATH, c4d.BFH_SCALEFIT, initw=250)
                        self.AddButton(BTN_BROWSE_RIGHT_IMAGE, c4d.BFH_RIGHT, initw=80, name="Browse...")
                        self.GroupEnd()
                    
                    self.GroupEnd()
                
                self.GroupEnd()  # TabGroupEnd
            
            # === Generation Options Group ===
            if self.GroupBegin(GROUP_OPTIONS, c4d.BFH_SCALEFIT, 2, 0, "Generation Options", c4d.BFV_BORDERGROUP_FOLD_OPEN):
                self.GroupBorderSpace(5, 5, 5, 5)
                self.GroupBorder(c4d.BORDER_GROUP_IN)
                
                # Face count
                self.AddStaticText(STATIC_FACE_COUNT_LABEL, c4d.BFH_LEFT, name="Face Count:")
                if self.GroupBegin(0, c4d.BFH_SCALEFIT, 2, 0, ""):
                    self.AddSlider(SLIDER_FACE_COUNT, c4d.BFH_SCALEFIT, initw=200)
                    self.AddEditNumberArrows(EDIT_FACE_COUNT, c4d.BFH_LEFT, initw=100)
                    self.GroupEnd()
                
                # Generation type
                self.AddStaticText(STATIC_GENERATE_TYPE_LABEL, c4d.BFH_LEFT, name="Type:")
                self.AddComboBox(COMBO_GENERATE_TYPE, c4d.BFH_LEFT, initw=150)
                self.AddChild(COMBO_GENERATE_TYPE, 0, "Normal (Textured)")
                self.AddChild(COMBO_GENERATE_TYPE, 1, "LowPoly")
                self.AddChild(COMBO_GENERATE_TYPE, 2, "Geometry (No Texture)")
                
                # Polygon type
                self.AddStaticText(STATIC_POLYGON_TYPE_LABEL, c4d.BFH_LEFT, name="Polygons:")
                self.AddComboBox(COMBO_POLYGON_TYPE, c4d.BFH_LEFT, initw=150)
                self.AddChild(COMBO_POLYGON_TYPE, 0, "Triangles")
                self.AddChild(COMBO_POLYGON_TYPE, 1, "Quadrilaterals")
                
                # PBR checkbox
                self.AddStaticText(0, c4d.BFH_LEFT, name="")
                self.AddCheckbox(CHK_ENABLE_PBR, c4d.BFH_LEFT, initw=0, inith=0, name="Enable PBR Materials")
                
                self.GroupEnd()
            
            # === API Settings Group ===
            if self.GroupBegin(GROUP_API_SETTINGS, c4d.BFH_SCALEFIT, 2, 0, "API Settings", c4d.BFV_BORDERGROUP_FOLD_OPEN):
                self.GroupBorderSpace(5, 5, 5, 5)
                self.GroupBorder(c4d.BORDER_GROUP_IN)
                
                self.AddStaticText(STATIC_API_KEY_LABEL, c4d.BFH_LEFT, name="API Key:")
                # Use password flag to mask characters
                try:
                    self.AddEditText(EDIT_API_KEY, c4d.BFH_SCALEFIT, initw=300, editflags=c4d.EDITTEXT_PASSWORD)
                except:
                    # Fallback if EDITTEXT_PASSWORD not available
                    self.AddEditText(EDIT_API_KEY, c4d.BFH_SCALEFIT, initw=300)
                
                self.GroupEnd()
            
            # === Action Buttons ===
            if self.GroupBegin(GROUP_BUTTONS, c4d.BFH_CENTER, 3, 0, ""):
                self.GroupBorderSpace(5, 10, 5, 5)
                
                self.AddButton(BTN_GENERATE, c4d.BFH_LEFT, initw=100, inith=25, name="Generate")
                self.AddButton(BTN_CANCEL, c4d.BFH_LEFT, initw=100, inith=25, name="Cancel")
                self.AddButton(BTN_CONVERT_TEXTURES, c4d.BFH_LEFT, initw=130, inith=25, name="Convert Textures")
                
                self.GroupEnd()
            
            # === Status Area ===
            if self.GroupBegin(GROUP_STATUS, c4d.BFH_SCALEFIT, 1, 0, ""):
                self.GroupBorderSpace(5, 5, 5, 5)
                self.GroupBorder(c4d.BORDER_GROUP_IN)
                
                if self.GroupBegin(0, c4d.BFH_SCALEFIT, 2, 0, ""):
                    self.AddStaticText(STATIC_STATUS_LABEL, c4d.BFH_LEFT, name="Status:")
                    self.AddStaticText(STATIC_STATUS_TEXT, c4d.BFH_SCALEFIT, name="Ready")
                    self.GroupEnd()
                
                # Progress bar (using custom gadget area)
                self.AddCustomGui(
                    PROGRESS_BAR, 
                    c4d.CUSTOMGUI_PROGRESSBAR, 
                    "", 
                    c4d.BFH_SCALEFIT, 
                    0, 10
                )
                
                self.GroupEnd()
            
            self.GroupEnd()
        
        return True
    
    def InitValues(self) -> bool:
        """Initialize dialog values"""
        # Set default values first
        self.SetInt32(SLIDER_FACE_COUNT, FACE_COUNT_DEFAULT, min=FACE_COUNT_MIN, max=FACE_COUNT_MAX, step=10000)
        self.SetInt32(EDIT_FACE_COUNT, FACE_COUNT_DEFAULT, min=FACE_COUNT_MIN, max=FACE_COUNT_MAX)
        self.SetInt32(COMBO_GENERATE_TYPE, 0)
        self.SetInt32(COMBO_POLYGON_TYPE, 0)
        self.SetBool(CHK_ENABLE_PBR, True)
        self.SetBool(CHK_USE_MULTI_VIEW, False)
        
        # Load saved preferences (including API key)
        self._load_preferences()
        
        # Hide multi-view options initially
        self._update_multiview_visibility()
        
        # Enable/disable cancel button
        self.Enable(BTN_CANCEL, False)
        
        # Ready to use - no SDK installation required
        self.SetString(STATIC_STATUS_TEXT, "Enter your fal.ai API key to begin")
        
        return True
    
    def Command(self, id: int, msg: c4d.BaseContainer) -> bool:
        """Handle UI commands"""
        
        # Face count slider/edit sync
        if id == SLIDER_FACE_COUNT:
            value = self.GetInt32(SLIDER_FACE_COUNT)
            self.SetInt32(EDIT_FACE_COUNT, value, min=FACE_COUNT_MIN, max=FACE_COUNT_MAX)
        
        elif id == EDIT_FACE_COUNT:
            value = self.GetInt32(EDIT_FACE_COUNT)
            value = max(FACE_COUNT_MIN, min(FACE_COUNT_MAX, value))
            self.SetInt32(SLIDER_FACE_COUNT, value, min=FACE_COUNT_MIN, max=FACE_COUNT_MAX)
        
        # Multi-view toggle
        elif id == CHK_USE_MULTI_VIEW:
            self._update_multiview_visibility()
        
        # Browse buttons
        elif id == BTN_BROWSE_IMAGE:
            self._browse_image(EDIT_IMAGE_PATH)
        elif id == BTN_BROWSE_BACK_IMAGE:
            self._browse_image(EDIT_BACK_IMAGE_PATH)
        elif id == BTN_BROWSE_LEFT_IMAGE:
            self._browse_image(EDIT_LEFT_IMAGE_PATH)
        elif id == BTN_BROWSE_RIGHT_IMAGE:
            self._browse_image(EDIT_RIGHT_IMAGE_PATH)
        
        # Generate button
        elif id == BTN_GENERATE:
            self._start_generation()
        
        # Cancel button
        elif id == BTN_CANCEL:
            self._cancel_generation()
        
        # Convert Textures button
        elif id == BTN_CONVERT_TEXTURES:
            self._convert_textures()
        
        return True
    
    def CoreMessage(self, id: int, msg: c4d.BaseContainer) -> bool:
        """Handle core messages including special events from thread"""
        
        # Handle our plugin's events
        if id == PLUGIN_ID:
            # BFM_CORE_PAR1 doesn't always work, so check thread state directly
            if self.generation_thread:
                # Update status text from thread
                self.SetString(STATIC_STATUS_TEXT, self.thread_status)
                
                # Update progress bar (safely - API varies by C4D version)
                try:
                    progress_bar = self.FindCustomGui(PROGRESS_BAR, c4d.CUSTOMGUI_PROGRESSBAR)
                    if progress_bar and hasattr(progress_bar, 'SetPercent'):
                        progress_bar.SetPercent(self.thread_progress * 100.0)
                except:
                    pass  # Progress bar update is non-critical
                
                # Check if thread finished (using our _finished flag)
                thread_finished = getattr(self.generation_thread, '_finished', False)
                thread_id = getattr(self.generation_thread, 'generation_id', 0)
                
                # Only process if it's the current generation
                if thread_finished and thread_id == self._current_generation_id and not getattr(self, '_completion_handled', False):
                    print(f"[fal.ai] CoreMessage: Generation #{thread_id} finished, checking result...")
                    if self.generation_thread.glb_path and os.path.exists(self.generation_thread.glb_path):
                        print(f"[fal.ai] CoreMessage: Calling _on_generation_complete")
                        self._on_generation_complete()
                    elif self.generation_thread.error_message:
                        print(f"[fal.ai] CoreMessage: Calling _on_generation_error")
                        self._on_generation_error()
            
            return True
        
        return super().CoreMessage(id, msg)
    
    def Timer(self, msg: c4d.BaseContainer) -> None:
        """Timer callback to check all thread statuses (parallel mode)"""
        try:
            # No threads to check
            if not self.generation_threads:
                if self._active_generations <= 0:
                    self.SetTimer(0)
                    self.SetString(STATIC_STATUS_TEXT, "Ready")
                return
            
            # Debug output every 5 seconds (10 timer calls)
            if not hasattr(self, '_timer_count'):
                self._timer_count = 0
            self._timer_count += 1
            if self._timer_count % 10 == 0:
                running = sum(1 for t in self.generation_threads if t.IsRunning())
                print(f"[fal.ai] Timer: {running} threads running, {self._active_generations} active")
            
            # Check each thread
            threads_to_remove = []
            for thread in self.generation_threads:
                thread_finished = getattr(thread, '_finished', False)
                thread_id = getattr(thread, 'generation_id', 0)
                already_handled = getattr(thread, '_result_handled', False)
                is_running = thread.IsRunning()
                
                # Skip if already processed
                if already_handled:
                    if not is_running:
                        threads_to_remove.append(thread)
                    continue
                
                # Thread finished - process result
                if thread_finished or not is_running:
                    thread._result_handled = True  # Mark as handled
                    self._active_generations = max(0, self._active_generations - 1)
                    
                    if thread.glb_path and os.path.exists(thread.glb_path):
                        print(f"[fal.ai] Generation #{thread_id} completed with GLB")
                        self._on_thread_complete(thread)
                    elif thread.error_message:
                        print(f"[fal.ai] Generation #{thread_id} error: {thread.error_message}")
                        self._on_thread_error(thread)
                    else:
                        print(f"[fal.ai] Generation #{thread_id} finished without result")
                        self._on_thread_error(thread)
                    
                    threads_to_remove.append(thread)
            
            # Clean up finished threads
            for thread in threads_to_remove:
                if thread in self.generation_threads:
                    self.generation_threads.remove(thread)
            
            # Update status
            if self._active_generations > 0:
                self.SetString(STATIC_STATUS_TEXT, f"Generating... ({self._active_generations} active)")
            else:
                self.SetString(STATIC_STATUS_TEXT, "Ready")
                self.SetTimer(0)
                self.Enable(BTN_CANCEL, False)
                
        except Exception as e:
            print(f"[fal.ai] Timer error: {e}")
            import traceback
            traceback.print_exc()
    
    def _browse_image(self, target_field: int) -> None:
        """Open file browser for image selection"""
        path = c4d.storage.LoadDialog(
            title="Select Image",
            type=c4d.FILESELECTTYPE_IMAGES,
            flags=c4d.FILESELECT_LOAD,
        )
        if path:
            self.SetString(target_field, path)
    
    def _update_multiview_visibility(self) -> None:
        """Show/hide multi-view image fields based on checkbox"""
        show = self.GetBool(CHK_USE_MULTI_VIEW)
        self.HideElement(GROUP_MULTI_VIEW, not show)
        self.LayoutChanged(TAB_IMAGE_TO_3D)
    
    def _get_generation_options(self) -> GenerationOptions:
        """Get current generation options from dialog"""
        gen_type_idx = self.GetInt32(COMBO_GENERATE_TYPE)
        gen_type = [GenerateType.NORMAL, GenerateType.LOW_POLY, GenerateType.GEOMETRY][gen_type_idx]
        
        poly_type_idx = self.GetInt32(COMBO_POLYGON_TYPE)
        poly_type = [PolygonType.TRIANGLE, PolygonType.QUADRILATERAL][poly_type_idx]
        
        return GenerationOptions(
            face_count=self.GetInt32(EDIT_FACE_COUNT),
            generate_type=gen_type,
            enable_pbr=self.GetBool(CHK_ENABLE_PBR),
            polygon_type=poly_type,
        )
    
    def _validate_input(self) -> tuple[bool, str]:
        """Validate input before generation"""
        # Check API key
        api_key = self.GetString(EDIT_API_KEY).strip()
        if not api_key:
            return False, "Please enter your fal.ai API key"
        
        # Check input based on current tab
        tab_id = self.GetInt32(TAB_MAIN)
        
        if tab_id == TAB_TEXT_TO_3D:
            prompt = self.GetString(EDIT_PROMPT).strip()
            if not prompt:
                return False, "Please enter a text prompt"
            if len(prompt) > 1024:
                return False, "Prompt cannot exceed 1024 characters"
        else:  # Image to 3D
            image_path = self.GetString(EDIT_IMAGE_PATH).strip()
            if not image_path:
                return False, "Please select an input image"
            if not os.path.exists(image_path):
                return False, f"Image file not found: {image_path}"
        
        return True, ""
    
    def _start_generation(self) -> None:
        """Start the generation process - supports multiple parallel generations"""
        # Clean up finished threads from the list
        self.generation_threads = [t for t in self.generation_threads if t.IsRunning()]
        
        # Validate input
        valid, error = self._validate_input()
        if not valid:
            gui.MessageDialog(error)
            return
        
        # Configure API
        api_key = self.GetString(EDIT_API_KEY).strip()
        try:
            self.api.configure(api_key)
        except FalApiError as e:
            gui.MessageDialog(f"API configuration error: {e}")
            return
        
        # Save preferences
        self._save_preferences()
        
        # Get current tab/mode
        tab_id = self.GetInt32(TAB_MAIN)
        mode = "text" if tab_id == TAB_TEXT_TO_3D else "image"
        
        # Get generation options
        options = self._get_generation_options()
        
        # Increment generation ID
        self._current_generation_id += 1
        current_id = self._current_generation_id
        self._active_generations += 1
        print(f"[fal.ai] Starting generation #{current_id} ({self._active_generations} active)")
        
        # Create and setup thread with unique ID
        new_thread = GenerationThread(self, generation_id=current_id)
        
        if mode == "text":
            new_thread.setup(
                api=self.api,
                mode="text",
                prompt=self.GetString(EDIT_PROMPT).strip(),
                options=options,
            )
        else:
            back_path = ""
            left_path = ""
            right_path = ""
            
            if self.GetBool(CHK_USE_MULTI_VIEW):
                back_path = self.GetString(EDIT_BACK_IMAGE_PATH).strip()
                left_path = self.GetString(EDIT_LEFT_IMAGE_PATH).strip()
                right_path = self.GetString(EDIT_RIGHT_IMAGE_PATH).strip()
            
            new_thread.setup(
                api=self.api,
                mode="image",
                image_path=self.GetString(EDIT_IMAGE_PATH).strip(),
                back_image_path=back_path,
                left_image_path=left_path,
                right_image_path=right_path,
                options=options,
            )
        
        # Add to list of active threads
        self.generation_threads.append(new_thread)
        self.generation_thread = new_thread  # Keep reference to latest for compatibility
        
        # Update UI state
        self.Enable(BTN_GENERATE, True)  # Always allow new generations
        self.Enable(BTN_CANCEL, True)
        self.SetString(STATIC_STATUS_TEXT, f"Generating... ({self._active_generations} active)")
        
        # Start thread
        new_thread.Start()
        
        # Start timer to check thread status
        self.SetTimer(500)  # Check every 500ms
    
    def _cancel_generation(self) -> None:
        """Cancel all running generations"""
        cancelled_count = 0
        
        # Cancel all threads in parallel mode
        for thread in self.generation_threads:
            if thread.IsRunning():
                thread.request_cancel()
                cancelled_count += 1
        
        # Also cancel legacy single thread reference
        if self.generation_thread and self.generation_thread.IsRunning():
            self.generation_thread.request_cancel()
        
        # Reset counters
        self._active_generations = 0
        self.generation_threads.clear()
        
        print(f"[fal.ai] Cancelled {cancelled_count} generation(s)")
        self.SetString(STATIC_STATUS_TEXT, f"Cancelled {cancelled_count} generation(s)")
        self.Enable(BTN_GENERATE, True)
        self.Enable(BTN_CANCEL, False)
        self.SetTimer(0)
        
        # Reset progress (safely)
        try:
            progress_bar = self.FindCustomGui(PROGRESS_BAR, c4d.CUSTOMGUI_PROGRESSBAR)
            if progress_bar and hasattr(progress_bar, 'SetPercent'):
                progress_bar.SetPercent(0)
        except:
            pass
    
    def _convert_textures(self) -> None:
        """Split metallic-roughness texture using external Python process"""
        print(f"[fal.ai] ===== CONVERT TEXTURES =====")
        
        # Ask user to select the texture
        tex_path = c4d.storage.LoadDialog(
            title="Select the Metallic-Roughness texture (orange/yellow image)",
            type=c4d.FILESELECTTYPE_IMAGES,
            flags=c4d.FILESELECT_LOAD,
        )
        
        if not tex_path:
            return
        
        print(f"[fal.ai] Selected: {tex_path}")
        self.SetString(STATIC_STATUS_TEXT, "Splitting texture...")
        
        # Path to the split script
        script_path = os.path.join(PLUGIN_DIR, "split_texture.py")
        
        if not os.path.exists(script_path):
            gui.MessageDialog("split_texture.py not found in plugin folder!")
            return
        
        # Run the script in a separate process
        import subprocess
        
        try:
            print(f"[fal.ai] Running split script...")
            
            # Use pythonw to avoid console window on Windows, or python3 on Mac/Linux
            python_exe = "python"
            if sys.platform == "win32":
                python_exe = "python"
            else:
                python_exe = "python3"
            
            # Run script and capture output
            result = subprocess.run(
                [python_exe, script_path, tex_path],
                capture_output=True,
                text=True,
                timeout=120  # 2 minute timeout
            )
            
            print(f"[fal.ai] Script output:\n{result.stdout}")
            
            if result.returncode == 0 or "Done!" in result.stdout:
                # Success - find the created files
                folder = os.path.dirname(tex_path)
                base_name = os.path.splitext(os.path.basename(tex_path))[0]
                metallic_path = os.path.join(folder, f"{base_name}_metallic.png")
                roughness_path = os.path.join(folder, f"{base_name}_roughness.png")
                
                self.SetString(STATIC_STATUS_TEXT, "Texture split complete!")
                
                msg = "Texture split successful!\n\n"
                if os.path.exists(metallic_path):
                    msg += f"Metallic: {metallic_path}\n"
                if os.path.exists(roughness_path):
                    msg += f"Roughness: {roughness_path}\n"
                
                gui.MessageDialog(msg)
            else:
                print(f"[fal.ai] Script error:\n{result.stderr}")
                self.SetString(STATIC_STATUS_TEXT, "Split failed")
                
                error_msg = result.stderr if result.stderr else "Unknown error"
                if "No module named 'PIL'" in error_msg or "Pillow" in error_msg:
                    gui.MessageDialog(
                        "Pillow not installed!\n\n"
                        "Open a terminal/command prompt and run:\n"
                        "pip install Pillow"
                    )
                else:
                    gui.MessageDialog(f"Script failed:\n{error_msg[:200]}")
                    
        except subprocess.TimeoutExpired:
            self.SetString(STATIC_STATUS_TEXT, "Timeout")
            gui.MessageDialog("Script timed out (>2 minutes)")
            
        except FileNotFoundError:
            self.SetString(STATIC_STATUS_TEXT, "Python not found")
            gui.MessageDialog(
                "Python not found!\n\n"
                "Make sure Python is installed and in your PATH.\n"
                "Download from: python.org"
            )
            
        except Exception as e:
            print(f"[fal.ai] Error: {e}")
            import traceback
            traceback.print_exc()
            self.SetString(STATIC_STATUS_TEXT, "Error")
            gui.MessageDialog(f"Error: {e}")
    
    def _on_thread_complete(self, thread: GenerationThread) -> None:
        """Handle successful completion of a specific thread (parallel mode)"""
        thread_id = getattr(thread, 'generation_id', 0)
        print(f"[fal.ai] Generation #{thread_id} completed!")
        
        glb_path = thread.glb_path
        if not glb_path or not os.path.exists(glb_path):
            print(f"[fal.ai] Generation #{thread_id}: GLB not found")
            gui.MessageDialog(f"Generation #{thread_id} failed: file not found")
            return
        
        # Create unique folder for this generation to isolate textures
        import time
        import shutil
        unique_id = f"fal_gen{thread_id}_{int(time.time())}"
        
        # Create folder in user's Documents or temp
        try:
            docs_folder = os.path.expanduser("~/Documents/fal_ai_generations")
            if not os.path.exists(docs_folder):
                os.makedirs(docs_folder)
            unique_folder = os.path.join(docs_folder, unique_id)
            os.makedirs(unique_folder, exist_ok=True)
        except:
            # Fallback to temp folder
            unique_folder = os.path.join(os.path.dirname(glb_path), unique_id)
            os.makedirs(unique_folder, exist_ok=True)
        
        # Copy GLB to unique folder
        unique_glb_path = os.path.join(unique_folder, f"{unique_id}.glb")
        try:
            shutil.copy2(glb_path, unique_glb_path)
            print(f"[fal.ai] Copied GLB to: {unique_glb_path}")
        except Exception as e:
            print(f"[fal.ai] Could not copy GLB: {e}, using original")
            unique_glb_path = glb_path
        
        # Import the GLB - C4D will extract textures to the unique folder
        print(f"[fal.ai] Importing GLB from generation #{thread_id}...")
        self._import_glb(unique_glb_path, unique_id)
        
        # Show notification
        c4d.StatusSetText(f"Generation #{thread_id} imported to {unique_folder}")
    
    def _on_thread_error(self, thread: GenerationThread) -> None:
        """Handle error in a specific thread (parallel mode)"""
        thread_id = getattr(thread, 'generation_id', 0)
        error_msg = thread.error_message or "Unknown error"
        print(f"[fal.ai] Generation #{thread_id} error: {error_msg}")
        
        # Don't show popup for each error in parallel mode, just log
        c4d.StatusSetText(f"Generation #{thread_id} failed: {error_msg[:30]}...")
    
    def _on_generation_complete(self) -> None:
        """Handle successful generation completion (legacy single-thread mode)"""
        print(f"[fal.ai] _on_generation_complete called")
        
        # Stop timer
        self.SetTimer(0)
        
        # Prevent multiple calls
        if not self.generation_thread:
            print(f"[fal.ai] No generation thread!")
            return
        
        # Check if this is the current generation (not an old one)
        thread_id = getattr(self.generation_thread, 'generation_id', 0)
        if thread_id != self._current_generation_id:
            print(f"[fal.ai] Ignoring old generation #{thread_id} (current is #{self._current_generation_id})")
            return
        
        # Check if already handled
        if hasattr(self, '_completion_handled') and self._completion_handled:
            print(f"[fal.ai] Completion already handled, skipping")
            return
        self._completion_handled = True
        print(f"[fal.ai] Processing generation #{thread_id}")
        
        # Update UI
        self.Enable(BTN_GENERATE, True)
        self.Enable(BTN_CANCEL, False)
        
        glb_path = self.generation_thread.glb_path
        print(f"[fal.ai] GLB path from thread: {glb_path}")
        
        if not glb_path:
            print(f"[fal.ai] GLB path is None or empty!")
            gui.MessageDialog("Generated file path not found")
            return
        
        if not os.path.exists(glb_path):
            print(f"[fal.ai] ERROR: GLB file does not exist at path: {glb_path}")
            gui.MessageDialog(f"Generated file not found at:\n{glb_path}")
            return
        
        file_size = os.path.getsize(glb_path)
        print(f"[fal.ai] File size: {file_size / 1024 / 1024:.1f} MB")
        
        if file_size == 0:
            print(f"[fal.ai] ERROR: GLB file is empty!")
            gui.MessageDialog(f"Downloaded file is empty:\n{glb_path}")
            return
        
        # Create unique folder for this generation to isolate textures
        import time
        import shutil
        unique_id = f"fal_gen{thread_id}_{int(time.time())}"
        
        # Create folder in user's Documents
        try:
            docs_folder = os.path.expanduser("~/Documents/fal_ai_generations")
            if not os.path.exists(docs_folder):
                os.makedirs(docs_folder)
            unique_folder = os.path.join(docs_folder, unique_id)
            os.makedirs(unique_folder, exist_ok=True)
        except:
            unique_folder = os.path.join(os.path.dirname(glb_path), unique_id)
            os.makedirs(unique_folder, exist_ok=True)
        
        # Copy GLB to unique folder
        unique_glb_path = os.path.join(unique_folder, f"{unique_id}.glb")
        try:
            shutil.copy2(glb_path, unique_glb_path)
            print(f"[fal.ai] Copied GLB to: {unique_glb_path}")
        except Exception as e:
            print(f"[fal.ai] Could not copy GLB: {e}")
            unique_glb_path = glb_path
        
        print(f"[fal.ai] Importing GLB from: {unique_glb_path}")
        # Import the model - textures will be extracted to unique folder
        self._import_glb(unique_glb_path, unique_id)
        
        self.SetString(STATIC_STATUS_TEXT, f"Imported to {unique_folder}")
    
    def _on_generation_error(self) -> None:
        """Handle generation error"""
        # Check if this is the current generation (not an old one)
        if self.generation_thread:
            thread_id = getattr(self.generation_thread, 'generation_id', 0)
            if thread_id != self._current_generation_id:
                print(f"[fal.ai] Ignoring error from old generation #{thread_id}")
                return
        
        self.Enable(BTN_GENERATE, True)
        self.Enable(BTN_CANCEL, False)
        
        error_msg = "Unknown error"
        if self.generation_thread:
            if self.generation_thread.IsRunning():
                self.generation_thread.End(wait=True)
            error_msg = self.generation_thread.error_message
        
        self.SetString(STATIC_STATUS_TEXT, f"Error: {error_msg[:50]}...")
        gui.MessageDialog(f"Generation failed:\n{error_msg}")
        
        # Reset progress (safely)
        try:
            progress_bar = self.FindCustomGui(PROGRESS_BAR, c4d.CUSTOMGUI_PROGRESSBAR)
            if progress_bar and hasattr(progress_bar, 'SetPercent'):
                progress_bar.SetPercent(0)
        except:
            pass
    
    def _import_glb(self, glb_path: str, unique_id: str = "") -> None:
        """Import GLB/OBJ file into Cinema 4D scene with unique material names"""
        print(f"[fal.ai] ===== STARTING IMPORT =====")
        print(f"[fal.ai] _import_glb called with: {glb_path}, unique_id: {unique_id}")
        
        # Verify file exists
        if not os.path.exists(glb_path):
            error_msg = f"GLB file does not exist: {glb_path}"
            print(f"[fal.ai] ERROR: {error_msg}")
            gui.MessageDialog(error_msg)
            return
        
        file_size = os.path.getsize(glb_path)
        print(f"[fal.ai] GLB file exists: {file_size / 1024 / 1024:.1f} MB")
        
        doc = documents.GetActiveDocument()
        if not doc:
            print(f"[fal.ai] ERROR: No active document!")
            gui.MessageDialog("No active document")
            return
        
        # Get materials before import
        materials_before = set()
        mat = doc.GetFirstMaterial()
        while mat:
            materials_before.add(mat.GetName())
            mat = mat.GetNext()
        
        # Import the file with all materials
        flags = c4d.SCENEFILTER_OBJECTS | c4d.SCENEFILTER_MATERIALS
        
        print(f"[fal.ai] Calling MergeDocument...")
        
        try:
            success = documents.MergeDocument(doc, glb_path, flags)
            print(f"[fal.ai] MergeDocument returned: {success}")
        except Exception as e:
            error_msg = f"MergeDocument exception: {e}"
            print(f"[fal.ai] ERROR: {error_msg}")
            import traceback
            traceback.print_exc()
            gui.MessageDialog(f"Import failed:\n{error_msg}")
            return
        
        if not success:
            print(f"[fal.ai] ERROR: MergeDocument returned False!")
            gui.MessageDialog(f"Failed to import model from:\n{glb_path}")
            return
        
        # Find newly imported materials (C4D created them from GLB)
        new_materials = []
        mat = doc.GetFirstMaterial()
        while mat:
            if mat.GetName() not in materials_before:
                new_materials.append(mat)
                print(f"[fal.ai] Found new material: {mat.GetName()}")
            mat = mat.GetNext()
        
        print(f"[fal.ai] New materials imported: {len(new_materials)}")
        
        # Rename materials with unique ID to avoid conflicts between generations
        if unique_id and new_materials:
            print(f"[fal.ai] Renaming materials with prefix: {unique_id}")
            for mat in new_materials:
                old_name = mat.GetName()
                new_name = f"{unique_id}_{old_name}"
                mat.SetName(new_name)
                print(f"[fal.ai] Renamed material: {old_name} -> {new_name}")
        
        # Also rename objects with unique ID
        if unique_id:
            # Find newly added objects (simple approach: rename root objects that were just added)
            obj = doc.GetFirstObject()
            renamed_objects = 0
            while obj:
                obj_name = obj.GetName()
                # Check if it looks like a GLB imported object (generic names)
                if obj_name in ["model", "mesh", "Model", "Mesh", "Object"] or obj_name.startswith("gltf"):
                    new_name = f"{unique_id}_{obj_name}"
                    obj.SetName(new_name)
                    renamed_objects += 1
                    print(f"[fal.ai] Renamed object: {obj_name} -> {new_name}")
                obj = obj.GetNext()
            if renamed_objects > 0:
                print(f"[fal.ai] Renamed {renamed_objects} object(s)")
        
        # Store GLB path for later texture conversion
        self._last_glb_path = glb_path
        
        print(f"[fal.ai] Model imported with {len(new_materials)} material(s)")
        print(f"[fal.ai] Use 'Convert Textures' button to split metallic-roughness and create Octane material")
        
        # Refresh the viewport
        c4d.EventAdd()
        print(f"[fal.ai] ===== IMPORT COMPLETE =====")
        gui.MessageDialog(f"Model imported successfully!\n\nID: {unique_id}\nCheck the Object Manager for your 3D model.")
    
    def _get_textures_from_c4d_material(self, mat, glb_folder: str) -> dict:
        """Extract texture file paths from a C4D material created by GLB import"""
        textures = {
            'color': None,
            'metalness': None,
            'roughness': None,
            'normal': None,
            'metallic_roughness_combined': None,  # Combined texture to split
        }
        
        try:
            # Check if it's a node material (C4D 2025+ uses node materials for GLB)
            if mat.GetType() != c4d.Mmaterial:
                print(f"[fal.ai] Material is node-based (type: {mat.GetType()})")
                # For node materials, search for textures in the GLB folder
                textures = self._find_textures_in_folder(glb_folder)
                return textures
            
            # Standard material - get shader textures
            # Color channel
            if mat[c4d.MATERIAL_USE_COLOR]:
                shader = mat[c4d.MATERIAL_COLOR_SHADER]
                if shader and shader.GetType() == c4d.Xbitmap:
                    textures['color'] = shader[c4d.BITMAPSHADER_FILENAME]
            
            # Bump/Normal channel
            if mat[c4d.MATERIAL_USE_BUMP]:
                shader = mat[c4d.MATERIAL_BUMP_SHADER]
                if shader and shader.GetType() == c4d.Xbitmap:
                    textures['normal'] = shader[c4d.BITMAPSHADER_FILENAME]
            
            # Reflectance channel - this often has the combined metallic-roughness
            if mat[c4d.MATERIAL_USE_REFLECTION]:
                ref_layer = mat.GetReflectionLayerIndex(0)
                if ref_layer:
                    layer_id = ref_layer.GetDataID()
                    roughness_shader = mat[c4d.REFLECTION_LAYER_MAIN_SHADER_ROUGHNESS + layer_id]
                    if roughness_shader and roughness_shader.GetType() == c4d.Xbitmap:
                        # This is likely the combined metallic-roughness texture
                        combined_path = roughness_shader[c4d.BITMAPSHADER_FILENAME]
                        textures['metallic_roughness_combined'] = combined_path
            
            print(f"[fal.ai] Extracted from standard material: {textures}")
            
        except Exception as e:
            print(f"[fal.ai] Error extracting textures from material: {e}")
        
        # If we couldn't find textures in the material, search the folder
        if not any([textures['color'], textures['normal'], textures['metallic_roughness_combined']]):
            print(f"[fal.ai] Searching for textures in folder: {glb_folder}")
            textures = self._find_textures_in_folder(glb_folder)
        
        return textures
    
    def _find_textures_in_folder(self, folder: str) -> dict:
        """Find texture files in a folder (C4D extracts them during GLB import)"""
        textures = {
            'color': None,
            'metalness': None,
            'roughness': None,
            'normal': None,
            'metallic_roughness_combined': None,
        }
        
        # Check the folder and tex subfolder
        search_dirs = [folder]
        tex_dir = os.path.join(folder, "tex")
        if os.path.exists(tex_dir):
            search_dirs.append(tex_dir)
        
        for search_dir in search_dirs:
            if not os.path.exists(search_dir):
                continue
                
            for filename in os.listdir(search_dir):
                filepath = os.path.join(search_dir, filename)
                if not os.path.isfile(filepath):
                    continue
                
                lower_name = filename.lower()
                
                # Identify texture type by filename
                if 'basecolor' in lower_name or 'diffuse' in lower_name or 'albedo' in lower_name or 'color' in lower_name:
                    if not textures['color']:
                        textures['color'] = filepath
                        print(f"[fal.ai] Found color: {filename}")
                
                elif 'normal' in lower_name:
                    if not textures['normal']:
                        textures['normal'] = filepath
                        print(f"[fal.ai] Found normal: {filename}")
                
                elif 'metallicroughness' in lower_name or 'metallic_roughness' in lower_name or 'orm' in lower_name:
                    if not textures['metallic_roughness_combined']:
                        textures['metallic_roughness_combined'] = filepath
                        print(f"[fal.ai] Found combined metallic-roughness: {filename}")
                
                elif 'metallic' in lower_name or 'metalness' in lower_name:
                    if not textures['metalness']:
                        textures['metalness'] = filepath
                        print(f"[fal.ai] Found metallic: {filename}")
                
                elif 'roughness' in lower_name:
                    if not textures['roughness']:
                        textures['roughness'] = filepath
                        print(f"[fal.ai] Found roughness: {filename}")
        
        return textures
    
    def _split_metallic_roughness_texture(self, combined_path: str, output_dir: str) -> dict:
        """
        Split combined metallic-roughness texture into separate maps.
        glTF spec: Green = Roughness, Blue = Metallic
        """
        result = {'metalness': None, 'roughness': None}
        
        if not combined_path or not os.path.exists(combined_path):
            return result
        
        print(f"[fal.ai] Splitting metallic-roughness texture: {combined_path}")
        
        try:
            # Try PIL first (best quality)
            try:
                from PIL import Image
                
                img = Image.open(combined_path)
                
                # Convert to RGB if needed
                if img.mode == 'RGBA':
                    r, g, b, a = img.split()
                elif img.mode == 'RGB':
                    r, g, b = img.split()
                else:
                    img = img.convert('RGB')
                    r, g, b = img.split()
                
                # glTF spec: Green = Roughness, Blue = Metallic
                base_name = os.path.splitext(os.path.basename(combined_path))[0]
                
                metallic_path = os.path.join(output_dir, f"{base_name}_metallic.png")
                roughness_path = os.path.join(output_dir, f"{base_name}_roughness.png")
                
                b.save(metallic_path)   # Blue channel = Metallic
                g.save(roughness_path)  # Green channel = Roughness
                
                result['metalness'] = metallic_path
                result['roughness'] = roughness_path
                
                print(f"[fal.ai] Split successful!")
                print(f"[fal.ai]   Metallic: {metallic_path}")
                print(f"[fal.ai]   Roughness: {roughness_path}")
                
            except ImportError:
                print(f"[fal.ai] PIL not available - cannot split texture")
                print(f"[fal.ai] Using combined texture for both channels")
                result['metalness'] = combined_path
                result['roughness'] = combined_path
                
        except Exception as e:
            print(f"[fal.ai] Error splitting texture: {e}")
            import traceback
            traceback.print_exc()
        
        return result
    
    def _create_octane_material(self, doc, textures: dict):
        """Create an Octane Universal Material with PBR textures"""
        # Octane plugin IDs
        OCTANE_UNIVERSAL_MAT = 1029501
        OCTANE_STANDARD_MAT = 1029500
        
        # Try to create Octane material
        oct_mat = c4d.BaseMaterial(OCTANE_UNIVERSAL_MAT)
        mat_type = "Universal"
        if not oct_mat:
            oct_mat = c4d.BaseMaterial(OCTANE_STANDARD_MAT)
            mat_type = "Standard"
        
        if not oct_mat:
            print(f"[fal.ai] Octane not installed - skipping Octane material")
            return None
        
        oct_mat.SetName("fal_octane_material")
        print(f"[fal.ai] Created Octane {mat_type} Material")
        
        # Insert material
        doc.InsertMaterial(oct_mat)
        
        # Log texture locations for manual setup in Octane
        print(f"[fal.ai] OCTANE TEXTURE PATHS (drag into material):")
        if textures.get('color'):
            print(f"[fal.ai]   ALBEDO:    {textures['color']}")
        if textures.get('metalness'):
            print(f"[fal.ai]   METALLIC:  {textures['metalness']}")
        if textures.get('roughness'):
            print(f"[fal.ai]   ROUGHNESS: {textures['roughness']}")
        if textures.get('normal'):
            print(f"[fal.ai]   NORMAL:    {textures['normal']}")
        
        return oct_mat
    
    def _create_c4d_pbr_material(self, doc, textures: dict):
        """Create a C4D standard material with PBR textures as fallback"""
        mat = c4d.BaseMaterial(c4d.Mmaterial)
        if not mat:
            return None
        
        mat.SetName("fal_pbr_material")
        
        # Color channel
        if textures.get('color'):
            mat[c4d.MATERIAL_USE_COLOR] = True
            shader = c4d.BaseShader(c4d.Xbitmap)
            shader[c4d.BITMAPSHADER_FILENAME] = textures['color']
            mat.InsertShader(shader)
            mat[c4d.MATERIAL_COLOR_SHADER] = shader
            mat[c4d.MATERIAL_COLOR_COLOR] = c4d.Vector(1, 1, 1)
            print(f"[fal.ai] C4D mat: Color = {os.path.basename(textures['color'])}")
        
        # Reflectance for roughness/metalness
        mat[c4d.MATERIAL_USE_REFLECTION] = True
        ref_layer = mat.GetReflectionLayerIndex(0)
        if ref_layer:
            layer_id = ref_layer.GetDataID()
            mat[c4d.REFLECTION_LAYER_MAIN_DISTRIBUTION + layer_id] = c4d.REFLECTION_DISTRIBUTION_GGX
            
            if textures.get('roughness'):
                shader = c4d.BaseShader(c4d.Xbitmap)
                shader[c4d.BITMAPSHADER_FILENAME] = textures['roughness']
                mat.InsertShader(shader)
                mat[c4d.REFLECTION_LAYER_MAIN_SHADER_ROUGHNESS + layer_id] = shader
                print(f"[fal.ai] C4D mat: Roughness = {os.path.basename(textures['roughness'])}")
        
        # Normal/Bump channel
        if textures.get('normal'):
            mat[c4d.MATERIAL_USE_BUMP] = True
            shader = c4d.BaseShader(c4d.Xbitmap)
            shader[c4d.BITMAPSHADER_FILENAME] = textures['normal']
            mat.InsertShader(shader)
            mat[c4d.MATERIAL_BUMP_SHADER] = shader
            mat[c4d.MATERIAL_BUMP_STRENGTH] = 1.0
            print(f"[fal.ai] C4D mat: Normal = {os.path.basename(textures['normal'])}")
        
        mat[c4d.MATERIAL_USE_LUMINANCE] = False
        mat[c4d.MATERIAL_USE_SPECULAR] = False
        
        mat.Update(True, True)
        doc.InsertMaterial(mat)
        
        print(f"[fal.ai] Created C4D PBR material: {mat.GetName()}")
        return mat
    
    def _create_octane_universal_material(self, doc, textures: dict):
        """Create an Octane Universal Material with PBR textures"""
        print(f"[fal.ai] Creating Octane Universal Material...")
        
        try:
            # Octane plugin IDs - these are from Octane for Cinema 4D
            # Material types
            OCTANE_UNIVERSAL_MAT = 1029501   # Octane Universal Material
            OCTANE_STANDARD_MAT = 1029500    # Octane Standard/Glossy Material (fallback)
            
            # Texture types
            OCTANE_IMAGE_TEX = 1029508       # Octane Image Texture
            OCTANE_FLOAT_TEX = 1029512       # Octane Float Image Texture (for grayscale)
            
            # Try Universal Material first, then Standard
            oct_mat = c4d.BaseMaterial(OCTANE_UNIVERSAL_MAT)
            mat_type = "Universal"
            
            if not oct_mat:
                oct_mat = c4d.BaseMaterial(OCTANE_STANDARD_MAT)
                mat_type = "Standard"
            
            if not oct_mat:
                print(f"[fal.ai] Could not create Octane Material - Octane not installed?")
                return self._create_standard_material(doc, textures)
            
            oct_mat.SetName("fal_generated_octane")
            print(f"[fal.ai] Created Octane {mat_type} Material")
            
            # Octane Universal Material channel IDs (c4d_symbols from Octane)
            # These are approximate - may vary by Octane version
            CHANNELS = {
                # Universal Material channels
                'albedo': [2101, 2001, 1001],        # Try multiple possible IDs
                'metallic': [2115, 2014, 1014],
                'roughness': [2119, 2018, 2005],
                'specular': [2103, 2003],
                'normal': [2143, 2200, 2042],
                'bump': [2141, 2041],
            }
            
            # Helper to create Octane texture node
            def create_image_texture(filepath, is_float=False):
                tex_type = OCTANE_FLOAT_TEX if is_float else OCTANE_IMAGE_TEX
                tex = c4d.BaseShader(tex_type)
                if not tex:
                    tex = c4d.BaseShader(OCTANE_IMAGE_TEX)
                if tex:
                    # Try common Octane texture filename parameter IDs
                    for param_id in [c4d.IMAGETEXTURE_FILE, 1000, 2000, 3000]:
                        try:
                            tex[param_id] = filepath
                            break
                        except:
                            continue
                    oct_mat.InsertShader(tex)
                return tex
            
            # Helper to set channel with texture
            def set_channel(channel_name, tex_path, is_float=False):
                if not tex_path or not os.path.exists(tex_path):
                    return False
                
                tex = create_image_texture(tex_path, is_float)
                if not tex:
                    return False
                
                # Try multiple possible parameter IDs for this channel
                for param_id in CHANNELS.get(channel_name, []):
                    try:
                        oct_mat[param_id] = tex
                        print(f"[fal.ai] Octane: Applied {channel_name}: {os.path.basename(tex_path)}")
                        return True
                    except:
                        continue
                
                print(f"[fal.ai] Octane: Could not find {channel_name} parameter")
                return False
            
            # Apply textures
            set_channel('albedo', textures.get('color'))
            set_channel('metallic', textures.get('metalness'), is_float=True)
            set_channel('roughness', textures.get('roughness'), is_float=True)
            set_channel('normal', textures.get('normal'))
            
            # Insert material
            doc.InsertMaterial(oct_mat)
            
            # Show texture locations for manual setup if needed
            tex_folder = os.path.dirname(textures.get('color', ''))
            print(f"[fal.ai] Octane Material created: {oct_mat.GetName()}")
            print(f"[fal.ai] Textures saved in: {tex_folder}")
            print(f"[fal.ai] If textures not connected, manually add from:")
            for tex_type, tex_path in textures.items():
                if tex_path:
                    print(f"[fal.ai]   {tex_type}: {tex_path}")
            
            return oct_mat
            
        except Exception as e:
            print(f"[fal.ai] Error creating Octane material: {e}")
            import traceback
            traceback.print_exc()
            return self._create_standard_material(doc, textures)
    
    def _create_glb_compatible_material(self, doc, textures: dict):
        """Create a C4D material optimized for GLB/glTF export"""
        print(f"[fal.ai] Creating GLB-compatible C4D material...")
        
        try:
            mat = c4d.BaseMaterial(c4d.Mmaterial)
            if not mat:
                return None
            
            mat.SetName("fal_GLB_export")
            
            # === COLOR CHANNEL (maps to glTF baseColorTexture) ===
            if textures.get('color'):
                mat[c4d.MATERIAL_USE_COLOR] = True
                shader = c4d.BaseShader(c4d.Xbitmap)
                shader[c4d.BITMAPSHADER_FILENAME] = textures['color']
                mat.InsertShader(shader)
                mat[c4d.MATERIAL_COLOR_SHADER] = shader
                # Set color to white so texture shows at full intensity
                mat[c4d.MATERIAL_COLOR_COLOR] = c4d.Vector(1, 1, 1)
                print(f"[fal.ai] GLB mat: Color = {os.path.basename(textures['color'])}")
            
            # === REFLECTANCE CHANNEL (maps to glTF metallic/roughness) ===
            mat[c4d.MATERIAL_USE_REFLECTION] = True
            
            # Remove default specular layer, add GGX layer for PBR
            # First, get the reflectance data
            ref_layer = mat.GetReflectionLayerIndex(0)
            
            if ref_layer:
                layer_id = ref_layer.GetDataID()
                
                # Set distribution to GGX (PBR standard)
                mat[c4d.REFLECTION_LAYER_MAIN_DISTRIBUTION + layer_id] = c4d.REFLECTION_DISTRIBUTION_GGX
                
                # Set layer type to Beckmann/GGX for PBR export
                mat[c4d.REFLECTION_LAYER_MAIN_VALUE_SPECULAR + layer_id] = 1.0
                
                # ROUGHNESS texture
                if textures.get('roughness'):
                    shader = c4d.BaseShader(c4d.Xbitmap)
                    shader[c4d.BITMAPSHADER_FILENAME] = textures['roughness']
                    mat.InsertShader(shader)
                    mat[c4d.REFLECTION_LAYER_MAIN_SHADER_ROUGHNESS + layer_id] = shader
                    print(f"[fal.ai] GLB mat: Roughness = {os.path.basename(textures['roughness'])}")
                
                # METALNESS - For GLB export, metalness should affect reflection color
                # In C4D, we use the Fresnel mode and layer color
                if textures.get('metalness'):
                    # Set Fresnel to Conductor (metallic) 
                    mat[c4d.REFLECTION_LAYER_FRESNEL_MODE + layer_id] = c4d.REFLECTION_FRESNEL_CONDUCTOR
                    
                    # Apply metalness as layer mask/strength
                    shader = c4d.BaseShader(c4d.Xbitmap)
                    shader[c4d.BITMAPSHADER_FILENAME] = textures['metalness']
                    mat.InsertShader(shader)
                    mat[c4d.REFLECTION_LAYER_TRANS_TEXTURE + layer_id] = shader
                    print(f"[fal.ai] GLB mat: Metalness = {os.path.basename(textures['metalness'])}")
            
            # === BUMP/NORMAL CHANNEL (maps to glTF normalTexture) ===
            if textures.get('normal'):
                mat[c4d.MATERIAL_USE_BUMP] = True
                shader = c4d.BaseShader(c4d.Xbitmap)
                shader[c4d.BITMAPSHADER_FILENAME] = textures['normal']
                mat.InsertShader(shader)
                mat[c4d.MATERIAL_BUMP_SHADER] = shader
                mat[c4d.MATERIAL_BUMP_STRENGTH] = 1.0  # Full strength for export
                print(f"[fal.ai] GLB mat: Normal = {os.path.basename(textures['normal'])}")
            
            # === LUMINANCE OFF (not needed for PBR) ===
            mat[c4d.MATERIAL_USE_LUMINANCE] = False
            
            # === SPECULAR OFF (using reflectance instead) ===
            mat[c4d.MATERIAL_USE_SPECULAR] = False
            
            mat.Update(True, True)
            doc.InsertMaterial(mat)
            
            print(f"[fal.ai] GLB-compatible material created: {mat.GetName()}")
            print(f"[fal.ai] Export tip: Use File > Export > glTF/GLB for best results")
            
            return mat
            
        except Exception as e:
            print(f"[fal.ai] Error creating GLB material: {e}")
            import traceback
            traceback.print_exc()
            return None
    
    def _create_standard_material(self, doc, textures: dict):
        """Create a standard Cinema 4D material with PBR-like setup"""
        print(f"[fal.ai] Creating standard material...")
        
        try:
            mat = c4d.BaseMaterial(c4d.Mmaterial)
            if not mat:
                print(f"[fal.ai] Could not create material")
                return None
            
            mat.SetName("fal_generated_material")
            
            # Apply color/diffuse texture
            if textures.get('color'):
                mat[c4d.MATERIAL_USE_COLOR] = True
                shader = c4d.BaseShader(c4d.Xbitmap)
                shader[c4d.BITMAPSHADER_FILENAME] = textures['color']
                mat.InsertShader(shader)
                mat[c4d.MATERIAL_COLOR_SHADER] = shader
                print(f"[fal.ai] Applied color: {os.path.basename(textures['color'])}")
            
            # Setup Reflectance channel for PBR (roughness + metalness)
            mat[c4d.MATERIAL_USE_REFLECTION] = True
            
            # Get the default reflectance layer and configure it for GGX/PBR
            ref_layer = mat.GetReflectionLayerIndex(0)
            if ref_layer:
                layer_id = ref_layer.GetDataID()
                
                # Set to GGX distribution for PBR
                mat[c4d.REFLECTION_LAYER_MAIN_DISTRIBUTION + layer_id] = c4d.REFLECTION_DISTRIBUTION_GGX
                
                # Apply Roughness texture to reflectance layer
                if textures.get('roughness'):
                    shader = c4d.BaseShader(c4d.Xbitmap)
                    shader[c4d.BITMAPSHADER_FILENAME] = textures['roughness']
                    mat.InsertShader(shader)
                    mat[c4d.REFLECTION_LAYER_MAIN_SHADER_ROUGHNESS + layer_id] = shader
                    print(f"[fal.ai] Applied roughness: {os.path.basename(textures['roughness'])}")
                
                # Apply Metalness as layer color/mask (affects reflectivity)
                # In classic C4D, metalness controls how much the base color affects reflections
                if textures.get('metalness'):
                    shader = c4d.BaseShader(c4d.Xbitmap)
                    shader[c4d.BITMAPSHADER_FILENAME] = textures['metalness']
                    mat.InsertShader(shader)
                    # Use metalness to control the layer's color (tints reflections for metals)
                    mat[c4d.REFLECTION_LAYER_COLOR_TEXTURE + layer_id] = shader
                    print(f"[fal.ai] Applied metalness: {os.path.basename(textures['metalness'])}")
            
            # Apply bump/normal
            if textures.get('normal') or textures.get('bump'):
                bump_path = textures.get('normal') or textures.get('bump')
                mat[c4d.MATERIAL_USE_BUMP] = True
                shader = c4d.BaseShader(c4d.Xbitmap)
                shader[c4d.BITMAPSHADER_FILENAME] = bump_path
                mat.InsertShader(shader)
                mat[c4d.MATERIAL_BUMP_SHADER] = shader
                mat[c4d.MATERIAL_BUMP_STRENGTH] = 0.1
                print(f"[fal.ai] Applied normal: {os.path.basename(bump_path)}")
            
            mat.Update(True, True)
            doc.InsertMaterial(mat)
            
            # Show texture folder location
            tex_folder = os.path.dirname(textures.get('color', ''))
            print(f"[fal.ai] Standard material created: {mat.GetName()}")
            print(f"[fal.ai] All textures saved in: {tex_folder}")
            print(f"[fal.ai] Texture mapping:")
            print(f"[fal.ai]   Color → Color channel")
            print(f"[fal.ai]   Roughness → Reflectance > Layer > Roughness")
            print(f"[fal.ai]   Metalness → Reflectance > Layer > Color")
            print(f"[fal.ai]   Normal → Bump channel")
            
            return mat
            
        except Exception as e:
            print(f"[fal.ai] Error creating standard material: {e}")
            import traceback
            traceback.print_exc()
            return None
    
    def _apply_material_to_object_recursive(self, obj, mat) -> None:
        """Apply material to object and all its children"""
        if not obj:
            return
        
        # Check if object can have materials (polygon objects, etc.)
        if obj.GetType() in [c4d.Opolygon, c4d.Onull]:
            # Remove existing texture tags
            tag = obj.GetFirstTag()
            while tag:
                next_tag = tag.GetNext()
                if tag.GetType() == c4d.Ttexture:
                    tag.Remove()
                tag = next_tag
            
            # Add new texture tag if it's a polygon object
            if obj.GetType() == c4d.Opolygon:
                tex_tag = c4d.TextureTag()
                tex_tag[c4d.TEXTURETAG_MATERIAL] = mat
                tex_tag[c4d.TEXTURETAG_PROJECTION] = c4d.TEXTURETAG_PROJECTION_UVW
                obj.InsertTag(tex_tag)
                print(f"[fal.ai] Applied material to: {obj.GetName()}")
        
        # Process children
        child = obj.GetDown()
        while child:
            self._apply_material_to_object_recursive(child, mat)
            child = child.GetNext()
    
    def _convert_node_material(self, doc, node_mat) -> None:
        """Convert a node material to a standard material with proper textures"""
        print(f"[fal.ai] Converting material: {node_mat.GetName()}")
        
        try:
            # Extract texture paths from the node material
            textures = self._extract_textures_from_node_material(node_mat)
            print(f"[fal.ai] Extracted textures: {textures}")
            
            if not textures:
                print(f"[fal.ai] No textures found, skipping conversion")
                return
            
            # Create a new standard material
            new_mat = c4d.BaseMaterial(c4d.Mmaterial)
            if not new_mat:
                print(f"[fal.ai] Failed to create new material")
                return
            
            new_mat.SetName(node_mat.GetName() + "_converted")
            
            # Apply textures to the standard material
            self._apply_textures_to_material(new_mat, textures)
            
            # Insert the new material
            doc.InsertMaterial(new_mat)
            
            # Find all objects using the old material and replace with new
            self._replace_material_on_objects(doc, node_mat, new_mat)
            
            # Remove the old node material
            node_mat.Remove()
            
            # Rename to original name
            new_mat.SetName(new_mat.GetName().replace("_converted", ""))
            
            print(f"[fal.ai] Material converted successfully: {new_mat.GetName()}")
            
        except Exception as e:
            print(f"[fal.ai] Error converting material: {e}")
            import traceback
            traceback.print_exc()
    
    def _extract_textures_from_node_material(self, mat) -> dict:
        """Extract texture file paths from a node material"""
        textures = {
            "color": None,
            "metalness": None,
            "roughness": None,
            "normal": None,
            "opacity": None,
            "bump": None,
        }
        
        try:
            # BEST METHOD: Use pre-extracted textures from GLB parsing
            if hasattr(self, '_extracted_textures') and self._extracted_textures:
                print(f"[fal.ai] Using pre-extracted textures from GLB")
                return self._extracted_textures.copy()
            
            # Fallback: Check if it's a standard material
            if mat.GetType() == c4d.Mmaterial:
                textures = self._extract_from_standard_material(mat)
                return textures
            
            # For node materials, try multiple extraction methods
            
            # Method 1: Try to access the node material graph directly
            textures = self._extract_from_node_graph(mat)
            if any(textures.values()):
                return textures
            
            # Method 2: Look for texture files in the document's texture paths
            textures = self._find_textures_in_document_paths(mat)
            if any(textures.values()):
                return textures
            
            # Method 3: Search temp directory for recently created textures
            textures = self._find_textures_in_temp()
            
        except Exception as e:
            print(f"[fal.ai] Error extracting textures: {e}")
            import traceback
            traceback.print_exc()
        
        return textures
    
    def _find_textures_in_document_paths(self, mat) -> dict:
        """Find textures in document's texture paths"""
        textures = {}
        
        try:
            doc = documents.GetActiveDocument()
            if not doc:
                return textures
            
            # Get document path
            doc_path = doc.GetDocumentPath()
            
            # Check for tex subfolder
            tex_folders = [
                os.path.join(doc_path, "tex") if doc_path else None,
                tempfile.gettempdir(),
            ]
            
            for folder in tex_folders:
                if folder and os.path.exists(folder):
                    textures = self._scan_folder_for_textures(folder)
                    if any(textures.values()):
                        return textures
                        
        except Exception as e:
            print(f"[fal.ai] Error finding textures in document paths: {e}")
        
        return textures
    
    def _find_textures_in_temp(self) -> dict:
        """Find recently extracted textures in temp directory"""
        textures = {}
        
        try:
            temp_dir = tempfile.gettempdir()
            
            # Look for texture files modified in the last 5 minutes
            import time
            cutoff_time = time.time() - 300  # 5 minutes
            
            recent_files = []
            for f in os.listdir(temp_dir):
                full_path = os.path.join(temp_dir, f)
                if os.path.isfile(full_path):
                    ext = os.path.splitext(f)[1].lower()
                    if ext in ['.png', '.jpg', '.jpeg', '.tif', '.tiff', '.bmp']:
                        mtime = os.path.getmtime(full_path)
                        if mtime > cutoff_time:
                            recent_files.append((full_path, f.lower()))
            
            # Classify textures by filename patterns
            for path, name in recent_files:
                if 'diffuse' in name or 'color' in name or 'albedo' in name or 'basecolor' in name:
                    textures["color"] = path
                elif 'metal' in name:
                    textures["metalness"] = path
                elif 'rough' in name:
                    textures["roughness"] = path
                elif 'normal' in name or 'nrm' in name:
                    textures["normal"] = path
                elif 'bump' in name or 'height' in name:
                    textures["bump"] = path
                elif 'opac' in name or 'alpha' in name or 'trans' in name:
                    textures["opacity"] = path
            
            # If no categorized textures found, try to use any recent image as color
            if not textures.get("color") and recent_files:
                textures["color"] = recent_files[0][0]
                    
        except Exception as e:
            print(f"[fal.ai] Error finding textures in temp: {e}")
        
        return textures
    
    def _scan_folder_for_textures(self, folder: str) -> dict:
        """Scan a folder for texture files and classify them"""
        textures = {}
        
        try:
            for f in os.listdir(folder):
                full_path = os.path.join(folder, f)
                if os.path.isfile(full_path):
                    ext = os.path.splitext(f)[1].lower()
                    if ext in ['.png', '.jpg', '.jpeg', '.tif', '.tiff', '.bmp']:
                        name = f.lower()
                        if 'diffuse' in name or 'color' in name or 'albedo' in name or 'basecolor' in name:
                            textures["color"] = full_path
                        elif 'metal' in name:
                            textures["metalness"] = full_path
                        elif 'rough' in name:
                            textures["roughness"] = full_path
                        elif 'normal' in name or 'nrm' in name:
                            textures["normal"] = full_path
                        elif 'bump' in name or 'height' in name:
                            textures["bump"] = full_path
                        elif 'opac' in name or 'alpha' in name or 'trans' in name:
                            textures["opacity"] = full_path
        except Exception as e:
            print(f"[fal.ai] Error scanning folder {folder}: {e}")
        
        return textures
    
    def _extract_from_standard_material(self, mat) -> dict:
        """Extract textures from a standard Cinema 4D material"""
        textures = {}
        
        # Color channel
        if mat[c4d.MATERIAL_USE_COLOR]:
            shader = mat[c4d.MATERIAL_COLOR_SHADER]
            if shader and shader.GetType() == c4d.Xbitmap:
                textures["color"] = shader[c4d.BITMAPSHADER_FILENAME]
        
        # Bump channel
        if mat[c4d.MATERIAL_USE_BUMP]:
            shader = mat[c4d.MATERIAL_BUMP_SHADER]
            if shader and shader.GetType() == c4d.Xbitmap:
                textures["bump"] = shader[c4d.BITMAPSHADER_FILENAME]
        
        # Alpha channel
        if mat[c4d.MATERIAL_USE_ALPHA]:
            shader = mat[c4d.MATERIAL_ALPHA_SHADER]
            if shader and shader.GetType() == c4d.Xbitmap:
                textures["opacity"] = shader[c4d.BITMAPSHADER_FILENAME]
        
        return textures
    
    def _extract_from_node_graph(self, mat) -> dict:
        """Extract textures from a node material graph"""
        textures = {}
        
        try:
            # Access the node material's graph
            # This is for Cinema 4D 2023+ node materials
            
            nodeMaterial = mat.GetNodeMaterialReference()
            if not nodeMaterial:
                print(f"[fal.ai] No node material reference found")
                return textures
            
            # Get the graph
            graph = nodeMaterial.GetGraph(c4d.NODESPACE_STANDARD)
            if not graph:
                # Try other node spaces
                graph = nodeMaterial.GetGraph(c4d.NODESPACE_REDSHIFT)
            
            if not graph:
                print(f"[fal.ai] No graph found in node material")
                return textures
            
            # Find all nodes in the graph
            root = graph.GetRoot()
            if not root:
                return textures
            
            # Traverse nodes to find texture nodes
            self._traverse_node_graph(root, textures)
            
        except Exception as e:
            print(f"[fal.ai] Error parsing node graph: {e}")
            
            # Fallback: Try to find textures in the material's container
            try:
                bc = mat.GetDataInstance()
                if bc:
                    for idx, value in bc:
                        if isinstance(value, str) and (value.endswith('.png') or value.endswith('.jpg') or value.endswith('.jpeg')):
                            # Found a texture path
                            if "color" in str(idx).lower() or "diffuse" in str(idx).lower():
                                textures["color"] = value
                            elif "metal" in str(idx).lower():
                                textures["metalness"] = value
                            elif "rough" in str(idx).lower():
                                textures["roughness"] = value
                            elif "normal" in str(idx).lower() or "bump" in str(idx).lower():
                                textures["normal"] = value
                            elif "opac" in str(idx).lower() or "alpha" in str(idx).lower():
                                textures["opacity"] = value
            except:
                pass
        
        return textures
    
    def _traverse_node_graph(self, node, textures: dict) -> None:
        """Recursively traverse node graph to find texture nodes"""
        try:
            # Check if this is a texture node
            node_type = node.GetType() if hasattr(node, 'GetType') else None
            
            # Look for image/texture nodes
            # The exact node types depend on the node space being used
            
            # Get child nodes
            children = node.GetChildren() if hasattr(node, 'GetChildren') else []
            for child in children:
                self._traverse_node_graph(child, textures)
                
        except Exception as e:
            pass
    
    def _apply_textures_to_material(self, mat, textures: dict) -> None:
        """Apply extracted textures to a standard material"""
        
        # Color/Diffuse texture
        if textures.get("color"):
            mat[c4d.MATERIAL_USE_COLOR] = True
            shader = c4d.BaseShader(c4d.Xbitmap)
            shader[c4d.BITMAPSHADER_FILENAME] = textures["color"]
            mat.InsertShader(shader)
            mat[c4d.MATERIAL_COLOR_SHADER] = shader
            print(f"[fal.ai] Applied color texture: {textures['color']}")
        
        # Reflectance channel for metalness/roughness
        mat[c4d.MATERIAL_USE_REFLECTION] = True
        
        # Set up reflectance layer for PBR
        reflectance = mat.GetReflectionLayerIndex(0)
        if reflectance:
            # Set to GGX for PBR-like behavior
            mat[c4d.REFLECTION_LAYER_MAIN_DISTRIBUTION + reflectance.GetDataID()] = c4d.REFLECTION_DISTRIBUTION_GGX
        
        # Roughness texture
        if textures.get("roughness"):
            shader = c4d.BaseShader(c4d.Xbitmap)
            shader[c4d.BITMAPSHADER_FILENAME] = textures["roughness"]
            mat.InsertShader(shader)
            if reflectance:
                mat[c4d.REFLECTION_LAYER_MAIN_SHADER_ROUGHNESS + reflectance.GetDataID()] = shader
            print(f"[fal.ai] Applied roughness texture: {textures['roughness']}")
        
        # Bump/Normal map
        if textures.get("normal") or textures.get("bump"):
            bump_tex = textures.get("normal") or textures.get("bump")
            mat[c4d.MATERIAL_USE_BUMP] = True
            shader = c4d.BaseShader(c4d.Xbitmap)
            shader[c4d.BITMAPSHADER_FILENAME] = bump_tex
            mat.InsertShader(shader)
            mat[c4d.MATERIAL_BUMP_SHADER] = shader
            mat[c4d.MATERIAL_BUMP_STRENGTH] = 0.2  # Reasonable default
            print(f"[fal.ai] Applied bump texture: {bump_tex}")
        
        # Opacity/Alpha texture
        if textures.get("opacity"):
            mat[c4d.MATERIAL_USE_ALPHA] = True
            shader = c4d.BaseShader(c4d.Xbitmap)
            shader[c4d.BITMAPSHADER_FILENAME] = textures["opacity"]
            mat.InsertShader(shader)
            mat[c4d.MATERIAL_ALPHA_SHADER] = shader
            print(f"[fal.ai] Applied opacity texture: {textures['opacity']}")
        
        # Update material preview
        mat.Update(True, True)
    
    def _replace_material_on_objects(self, doc, old_mat, new_mat) -> None:
        """Replace old material with new material on all objects"""
        
        def process_object(obj):
            if not obj:
                return
            
            # Check texture tags on this object
            tag = obj.GetFirstTag()
            while tag:
                if tag.GetType() == c4d.Ttexture:
                    if tag[c4d.TEXTURETAG_MATERIAL] == old_mat:
                        tag[c4d.TEXTURETAG_MATERIAL] = new_mat
                        print(f"[fal.ai] Replaced material on object: {obj.GetName()}")
                tag = tag.GetNext()
            
            # Process children
            process_object(obj.GetDown())
            # Process siblings
            process_object(obj.GetNext())
        
        # Start from the first object in the document
        process_object(doc.GetFirstObject())
    
    def _load_preferences(self) -> None:
        """Load saved preferences including API key"""
        bc = plugins.GetWorldPluginData(PLUGIN_ID)
        if bc is None:
            return
        
        # Load API key if saved
        api_key = bc.GetString(PREF_API_KEY)
        if api_key:
            self.SetString(EDIT_API_KEY, api_key)
        
        # Load generation options only (not API key for security)
        face_count = bc.GetInt32(PREF_FACE_COUNT, FACE_COUNT_DEFAULT)
        self.SetInt32(SLIDER_FACE_COUNT, face_count, min=FACE_COUNT_MIN, max=FACE_COUNT_MAX)
        self.SetInt32(EDIT_FACE_COUNT, face_count, min=FACE_COUNT_MIN, max=FACE_COUNT_MAX)
        
        gen_type = bc.GetInt32(PREF_GENERATE_TYPE, 0)
        self.SetInt32(COMBO_GENERATE_TYPE, gen_type)
        
        enable_pbr = bc.GetBool(PREF_ENABLE_PBR, True)
        self.SetBool(CHK_ENABLE_PBR, enable_pbr)
        
        poly_type = bc.GetInt32(PREF_POLYGON_TYPE, 0)
        self.SetInt32(COMBO_POLYGON_TYPE, poly_type)
    
    def _save_preferences(self) -> None:
        """Save preferences including API key"""
        bc = c4d.BaseContainer()
        
        # Save API key
        api_key = self.GetString(EDIT_API_KEY).strip()
        if api_key:
            bc.SetString(PREF_API_KEY, api_key)
        
        # Save generation options
        bc.SetInt32(PREF_FACE_COUNT, self.GetInt32(EDIT_FACE_COUNT))
        bc.SetInt32(PREF_GENERATE_TYPE, self.GetInt32(COMBO_GENERATE_TYPE))
        bc.SetBool(PREF_ENABLE_PBR, self.GetBool(CHK_ENABLE_PBR))
        bc.SetInt32(PREF_POLYGON_TYPE, self.GetInt32(COMBO_POLYGON_TYPE))
        
        plugins.SetWorldPluginData(PLUGIN_ID, bc)
    
    def AskClose(self) -> bool:
        """Called when user tries to close dialog"""
        # Cancel any running generation
        if self.generation_thread and self.generation_thread.IsRunning():
            if gui.QuestionDialog("Generation in progress. Cancel and close?"):
                self._cancel_generation()
                return False  # Allow close
            return True  # Don't close
        return False  # Allow close


class FalGeneratorCommand(plugins.CommandData):
    """Command plugin that opens the fal.ai Generator dialog"""
    
    dialog: Optional[FalGeneratorDialog] = None
    
    def Execute(self, doc: c4d.documents.BaseDocument) -> bool:
        """Execute the command - open the dialog"""
        if self.dialog is None:
            self.dialog = FalGeneratorDialog()
        
        return self.dialog.Open(
            dlgtype=c4d.DLG_TYPE_ASYNC,
            pluginid=PLUGIN_ID,
            defaultw=450,
            defaulth=500,
        )
    
    def RestoreLayout(self, sec_ref) -> bool:
        """Restore dialog when Cinema 4D restarts"""
        if self.dialog is None:
            self.dialog = FalGeneratorDialog()
        
        return self.dialog.Restore(pluginid=PLUGIN_ID, secret=sec_ref)


def main() -> None:
    """Plugin entry point"""
    # Get icon path
    icon_path = os.path.join(PLUGIN_DIR, "res", "icon.tif")
    icon = None
    if os.path.exists(icon_path):
        icon = c4d.bitmaps.BaseBitmap()
        if icon.InitWith(icon_path)[0] != c4d.IMAGERESULT_OK:
            icon = None
    
    # Register the command plugin
    plugins.RegisterCommandPlugin(
        id=PLUGIN_ID,
        str="fal.ai 3D Generator",
        info=0,
        icon=icon,
        help="Generate 3D models using fal.ai API",
        dat=FalGeneratorCommand(),
    )
    
    print("fal.ai 3D Generator plugin loaded")


# Execute when loaded by Cinema 4D
if __name__ == "__main__":
    main()
