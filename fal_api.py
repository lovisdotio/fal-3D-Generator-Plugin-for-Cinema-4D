"""
fal.ai API Module for Cinema 4D Plugin
Handles all communication with the fal.ai API for 3D generation.

Uses pure HTTP requests (urllib) - NO external dependencies required!
"""

import os
import sys
import json
import time
import tempfile
import urllib.request
import urllib.error
import urllib.parse
import base64
import mimetypes
from typing import Optional, Dict, Any, Callable, Tuple
from dataclasses import dataclass
from enum import Enum

# API Base URL
FAL_API_BASE = "https://queue.fal.run"

# API Endpoints (full path for submission)
ENDPOINT_TEXT_TO_3D = "fal-ai/hunyuan3d-v3/text-to-3d"
ENDPOINT_IMAGE_TO_3D = "fal-ai/hunyuan3d-v3/image-to-3d"

# Base model ID for status/result queries (WITHOUT subpath!)
# According to fal.ai docs: subpaths are NOT included when checking status/results
MODEL_BASE_ID = "fal-ai/hunyuan3d-v3"


class GenerateType(Enum):
    """Generation type options for Hunyuan3D"""
    NORMAL = "Normal"       # Textured model
    LOW_POLY = "LowPoly"    # Polygon reduction
    GEOMETRY = "Geometry"   # White model without texture


class PolygonType(Enum):
    """Polygon type options"""
    TRIANGLE = "triangle"
    QUADRILATERAL = "quadrilateral"


class JobStatus(Enum):
    """Status of a generation job"""
    PENDING = "PENDING"
    IN_QUEUE = "IN_QUEUE"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


@dataclass
class GenerationOptions:
    """Options for 3D generation"""
    face_count: int = 500000
    generate_type: GenerateType = GenerateType.NORMAL
    enable_pbr: bool = True
    polygon_type: PolygonType = PolygonType.TRIANGLE
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert options to API-compatible dictionary"""
        return {
            "face_count": self.face_count,
            "generate_type": self.generate_type.value,
            "enable_pbr": self.enable_pbr,
            "polygon_type": self.polygon_type.value,
        }


@dataclass
class GenerationResult:
    """Result from a 3D generation job"""
    glb_url: Optional[str] = None
    obj_url: Optional[str] = None
    fbx_url: Optional[str] = None
    usdz_url: Optional[str] = None
    thumbnail_url: Optional[str] = None
    seed: Optional[int] = None
    
    @classmethod
    def from_api_response(cls, data: Dict[str, Any]) -> "GenerationResult":
        """Create result from API response"""
        model_urls = data.get("model_urls", {}) or {}
        
        # Helper to safely get URL from potentially None values
        def safe_get_url(obj):
            if obj and isinstance(obj, dict):
                return obj.get("url")
            return None
        
        # Get model_glb URL (primary) or fall back to model_urls.glb
        model_glb = data.get("model_glb")
        glb_url = safe_get_url(model_glb) or safe_get_url(model_urls.get("glb"))
        
        return cls(
            glb_url=glb_url,
            obj_url=safe_get_url(model_urls.get("obj")),
            fbx_url=safe_get_url(model_urls.get("fbx")),
            usdz_url=safe_get_url(model_urls.get("usdz")),
            thumbnail_url=safe_get_url(data.get("thumbnail")),
            seed=data.get("seed"),
        )


class FalApiError(Exception):
    """Custom exception for fal.ai API errors"""
    pass


class FalApi:
    """
    Wrapper for fal.ai API communication.
    Uses pure HTTP requests - no external SDK required!
    """
    
    def __init__(self, api_key: Optional[str] = None):
        """
        Initialize the API wrapper.
        
        Args:
            api_key: fal.ai API key. If not provided, will look for FAL_KEY env var.
        """
        self._api_key = api_key
        self._configured = False
        
    def configure(self, api_key: str) -> None:
        """
        Configure the API with credentials.
        
        Args:
            api_key: fal.ai API key
        """
        self._api_key = api_key
        os.environ["FAL_KEY"] = api_key
        self._configured = True
    
    def is_configured(self) -> bool:
        """Check if API is configured"""
        return self._configured or bool(self._api_key) or "FAL_KEY" in os.environ
    
    def _get_api_key(self) -> str:
        """Get the API key"""
        if self._api_key:
            return self._api_key
        return os.environ.get("FAL_KEY", "")
    
    def _ensure_configured(self) -> None:
        """Ensure API is configured before making calls"""
        if not self._get_api_key():
            raise FalApiError("API key not configured. Call configure() first.")
    
    def _make_request(
        self, 
        method: str, 
        url: str, 
        data: Optional[Dict] = None,
        timeout: int = 60
    ) -> Dict[str, Any]:
        """
        Make an HTTP request to fal.ai API.
        
        Args:
            method: HTTP method (GET, POST, etc.)
            url: Full URL
            data: JSON data to send
            timeout: Request timeout in seconds
            
        Returns:
            JSON response as dictionary
        """
        headers = {
            "Authorization": f"Key {self._get_api_key()}",
            "Content-Type": "application/json",
            "User-Agent": "Cinema4D-fal-plugin/1.0",
        }
        
        body = None
        if data:
            body = json.dumps(data).encode("utf-8")
        
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                response_data = response.read().decode("utf-8")
                if response_data:
                    return json.loads(response_data)
                return {}
        except urllib.error.HTTPError as e:
            error_body = e.read().decode("utf-8") if e.fp else ""
            try:
                error_json = json.loads(error_body)
                error_msg = error_json.get("detail", error_body)
            except:
                error_msg = error_body or str(e)
            raise FalApiError(f"API error ({e.code}): {error_msg}")
        except urllib.error.URLError as e:
            raise FalApiError(f"Network error: {e.reason}")
    
    def _submit_request(self, endpoint: str, input_data: Dict[str, Any]) -> str:
        """
        Submit a request to the fal.ai queue.
        
        Args:
            endpoint: API endpoint
            input_data: Input parameters
            
        Returns:
            Request ID
        """
        url = f"{FAL_API_BASE}/{endpoint}"
        response = self._make_request("POST", url, input_data)
        
        request_id = response.get("request_id")
        if not request_id:
            raise FalApiError("No request_id in response")
        
        return request_id
    
    def _get_status(self, endpoint: str, request_id: str) -> Dict[str, Any]:
        """
        Get the status of a queued request.
        
        NOTE: According to fal.ai docs, status/result endpoints should use
        the BASE model ID without subpaths like /text-to-3d or /image-to-3d
        
        Args:
            endpoint: API endpoint (used for reference, but we use MODEL_BASE_ID)
            request_id: Request ID
            
        Returns:
            Status response
        """
        # Use base model ID for status (without subpath like /text-to-3d)
        url = f"https://queue.fal.run/{MODEL_BASE_ID}/requests/{request_id}/status"
        print(f"[fal.ai] Checking status: {url}")
        return self._make_request("GET", url)
    
    def _get_result(self, endpoint: str, request_id: str) -> Dict[str, Any]:
        """
        Get the result of a completed request.
        
        NOTE: According to fal.ai docs, status/result endpoints should use
        the BASE model ID without subpaths like /text-to-3d or /image-to-3d
        
        Args:
            endpoint: API endpoint (used for reference, but we use MODEL_BASE_ID)
            request_id: Request ID
            
        Returns:
            Result response
        """
        # Use base model ID for result (without subpath like /text-to-3d)
        url = f"https://queue.fal.run/{MODEL_BASE_ID}/requests/{request_id}"
        print(f"[fal.ai] Getting result: {url}")
        return self._make_request("GET", url, timeout=120)
    
    def submit_text_to_3d(
        self, 
        prompt: str, 
        options: Optional[GenerationOptions] = None
    ) -> str:
        """
        Submit a text-to-3D generation request.
        
        Args:
            prompt: Text description of the 3D model to generate
            options: Generation options
            
        Returns:
            Request ID for tracking the job
        """
        self._ensure_configured()
        
        if not prompt or not prompt.strip():
            raise FalApiError("Prompt cannot be empty")
        
        if len(prompt) > 1024:
            raise FalApiError("Prompt cannot exceed 1024 characters")
        
        opts = options or GenerationOptions()
        input_data = {"prompt": prompt.strip(), **opts.to_dict()}
        
        return self._submit_request(ENDPOINT_TEXT_TO_3D, input_data)
    
    def submit_image_to_3d(
        self,
        image_url: str,
        options: Optional[GenerationOptions] = None,
        back_image_url: Optional[str] = None,
        left_image_url: Optional[str] = None,
        right_image_url: Optional[str] = None,
    ) -> str:
        """
        Submit an image-to-3D generation request.
        
        Args:
            image_url: URL of the input image (front view)
            options: Generation options
            back_image_url: Optional back view image URL
            left_image_url: Optional left view image URL
            right_image_url: Optional right view image URL
            
        Returns:
            Request ID for tracking the job
        """
        self._ensure_configured()
        
        if not image_url:
            raise FalApiError("Image URL cannot be empty")
        
        opts = options or GenerationOptions()
        input_data = {
            "input_image_url": image_url,
            **opts.to_dict()
        }
        
        # Add optional multi-view images
        if back_image_url:
            input_data["back_image_url"] = back_image_url
        if left_image_url:
            input_data["left_image_url"] = left_image_url
        if right_image_url:
            input_data["right_image_url"] = right_image_url
        
        return self._submit_request(ENDPOINT_IMAGE_TO_3D, input_data)
    
    def check_status(self, endpoint: str, request_id: str) -> Dict[str, Any]:
        """
        Check the status of a generation request.
        
        Args:
            endpoint: API endpoint used for the request
            request_id: Request ID returned from submit
            
        Returns:
            Status dictionary with 'status' key and optional 'logs'
        """
        self._ensure_configured()
        
        status_response = self._get_status(endpoint, request_id)
        
        # Debug: print raw response
        print(f"[fal.ai] Status response: {status_response}")
        
        # Convert to standard format - handle different response formats
        status_value = status_response.get("status", "UNKNOWN")
        
        # Normalize status values (fal.ai may use different formats)
        status_upper = str(status_value).upper()
        if status_upper in ("COMPLETED", "SUCCEEDED", "SUCCESS", "DONE"):
            status_value = "COMPLETED"
        elif status_upper in ("IN_PROGRESS", "PROCESSING", "RUNNING"):
            status_value = "IN_PROGRESS"
        elif status_upper in ("IN_QUEUE", "QUEUED", "PENDING"):
            status_value = "IN_QUEUE"
        elif status_upper in ("FAILED", "ERROR", "FAILURE"):
            status_value = "FAILED"
        
        result = {
            "status": status_value,
            "logs": [],
        }
        
        logs = status_response.get("logs", [])
        if logs:
            if isinstance(logs, list):
                result["logs"] = [
                    log.get("message", str(log)) if isinstance(log, dict) else str(log) 
                    for log in logs
                ]
        
        return result
    
    def get_result(self, endpoint: str, request_id: str) -> GenerationResult:
        """
        Get the result of a completed generation request.
        
        Args:
            endpoint: API endpoint used for the request
            request_id: Request ID returned from submit
            
        Returns:
            GenerationResult with URLs to generated assets
        """
        self._ensure_configured()
        
        result = self._get_result(endpoint, request_id)
        
        # Debug: print full result
        print(f"[fal.ai] Full result response: {result}")
        
        parsed = GenerationResult.from_api_response(result)
        print(f"[fal.ai] Parsed result - GLB: {parsed.glb_url}, OBJ: {parsed.obj_url}")
        
        return parsed
    
    def upload_image(self, file_path: str) -> str:
        """
        Upload a local image file to fal.ai storage.
        Returns a data URI that can be used directly in API calls.
        
        Args:
            file_path: Path to local image file
            
        Returns:
            Data URI of the image
        """
        self._ensure_configured()
        
        if not os.path.exists(file_path):
            raise FalApiError(f"File not found: {file_path}")
        
        # Read file
        with open(file_path, "rb") as f:
            file_data = f.read()
        
        # Get mime type from extension
        ext = os.path.splitext(file_path)[1].lower()
        mime_types = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".gif": "image/gif",
            ".webp": "image/webp",
        }
        content_type = mime_types.get(ext, "image/png")
        
        # Create data URI (base64 encoded)
        base64_data = base64.b64encode(file_data).decode("utf-8")
        data_uri = f"data:{content_type};base64,{base64_data}"
        
        return data_uri


def download_file(url: str, dest_path: Optional[str] = None) -> str:
    """
    Download a file from URL to local path.
    
    Args:
        url: URL to download from
        dest_path: Destination path. If None, creates temp file.
        
    Returns:
        Path to downloaded file
    """
    if dest_path is None:
        # Create temp file with appropriate extension
        ext = ".glb"  # Default
        if ".obj" in url:
            ext = ".obj"
        elif ".fbx" in url:
            ext = ".fbx"
        elif ".usdz" in url:
            ext = ".usdz"
        
        fd, dest_path = tempfile.mkstemp(suffix=ext, prefix="fal_generated_")
        os.close(fd)
    
    try:
        # Download with urllib (no external dependencies)
        print(f"[fal.ai] Starting download to: {dest_path}")
        req = urllib.request.Request(url, headers={"User-Agent": "Cinema4D-fal-plugin/1.0"})
        
        with urllib.request.urlopen(req, timeout=7200) as response:  # 2 hours total timeout
            # Get file size if available
            total_size = response.headers.get('Content-Length')
            if total_size:
                total_size = int(total_size)
                print(f"[fal.ai] File size: {total_size / 1024 / 1024:.1f} MB")
            
            with open(dest_path, "wb") as f:
                # Download in chunks
                chunk_size = 65536  # 64KB chunks for faster download
                downloaded = 0
                last_progress = 0
                chunk_count = 0
                max_chunks_without_data = 1000  # Safety limit
                
                while True:
                    try:
                        chunk = response.read(chunk_size)
                        if not chunk:
                            break
                        f.write(chunk)
                        f.flush()  # Force write to disk immediately
                        downloaded += len(chunk)
                        chunk_count += 1
                        
                        # Log progress every 10%
                        if total_size:
                            progress = int((downloaded / total_size) * 100)
                            if progress >= last_progress + 10:
                                print(f"[fal.ai] Download progress: {progress}% ({downloaded / 1024 / 1024:.1f} MB / {total_size / 1024 / 1024:.1f} MB)")
                                last_progress = progress
                        else:
                            # No total size - log every 100 chunks
                            if chunk_count % 100 == 0:
                                print(f"[fal.ai] Downloaded {chunk_count} chunks ({downloaded / 1024 / 1024:.1f} MB)...")
                        
                        # Safety check
                        if chunk_count > max_chunks_without_data and not total_size:
                            print(f"[fal.ai] Warning: Large download, continuing...")
                            max_chunks_without_data += 1000
                        
                        # Verify file is actually being written (every 50 chunks)
                        if chunk_count % 50 == 0:
                            try:
                                file_size = os.path.getsize(dest_path)
                                if file_size != downloaded:
                                    print(f"[fal.ai] Warning: File size mismatch! On disk: {file_size}, Expected: {downloaded}")
                            except:
                                pass
                    
                    except Exception as e:
                        print(f"[fal.ai] Error reading chunk: {e}")
                        import traceback
                        traceback.print_exc()
                        raise
        
        # Verify final file size
        try:
            file_size = os.path.getsize(dest_path)
            print(f"[fal.ai] File written to disk: {file_size / 1024 / 1024:.1f} MB")
            if file_size != downloaded:
                print(f"[fal.ai] Warning: Size mismatch! Downloaded: {downloaded}, On disk: {file_size}")
        except Exception as e:
            print(f"[fal.ai] Could not verify file size: {e}")
        
        # Final progress message
        if total_size:
            final_progress = int((downloaded / total_size) * 100)
            if final_progress < 100:
                print(f"[fal.ai] Download progress: 100% (final: {downloaded} bytes)")
        
        print(f"[fal.ai] Download complete: {dest_path} ({downloaded / 1024 / 1024:.1f} MB)")
        return dest_path
    
    except urllib.error.URLError as e:
        raise FalApiError(f"Failed to download file: {e}")
    except IOError as e:
        raise FalApiError(f"Failed to save file: {e}")


# SDK is always "available" now since we use pure HTTP
def check_sdk_available() -> Tuple[bool, str]:
    """
    Check if API is available (always True now - no SDK needed).
    
    Returns:
        Tuple of (available: bool, message: str)
    """
    return True, "Using built-in HTTP client (no SDK required)"


def check_and_install_sdk() -> Tuple[bool, str]:
    """
    Check if SDK is available (always True now - no SDK needed).
    
    Returns:
        Tuple of (available: bool, message: str)
    """
    return True, "No SDK installation required - using built-in HTTP client"


def extract_textures_from_glb(glb_path: str, output_dir: Optional[str] = None) -> Dict[str, str]:
    """
    Extract embedded textures from a GLB file - MEMORY OPTIMIZED VERSION.
    Reads file in chunks to avoid memory issues with large files.
    Splits combined metallic-roughness textures into individual maps.
    
    Args:
        glb_path: Path to the GLB file
        output_dir: Directory to save extracted textures (default: same as GLB)
        
    Returns:
        Dictionary mapping texture type to file path
    """
    import struct
    
    textures = {}
    
    if output_dir is None:
        output_dir = os.path.dirname(glb_path)
    
    # Create tex subfolder
    tex_dir = os.path.join(output_dir, "tex")
    os.makedirs(tex_dir, exist_ok=True)
    
    try:
        with open(glb_path, 'rb') as f:
            # Read header (12 bytes)
            magic = f.read(4)
            if magic != b'glTF':
                print(f"[fal.ai] Not a valid GLB file: {glb_path}")
                return textures
            
            version, total_length = struct.unpack('<II', f.read(8))
            print(f"[fal.ai] GLB version: {version}, total length: {total_length / 1024 / 1024:.1f} MB")
            
            # Read JSON chunk (first chunk) - this is small
            json_chunk_length, json_chunk_type = struct.unpack('<II', f.read(8))
            if json_chunk_type != 0x4E4F534A:  # JSON
                print(f"[fal.ai] First chunk is not JSON")
                return textures
            
            json_data = json.loads(f.read(json_chunk_length).decode('utf-8'))
            
            # Read binary chunk header (but NOT the data yet!)
            bin_chunk_length, bin_chunk_type = struct.unpack('<II', f.read(8))
            if bin_chunk_type != 0x004E4942:  # BIN
                print(f"[fal.ai] Second chunk is not BIN")
                return textures
            
            # Remember where binary data starts
            bin_data_start = f.tell()
            
            # Parse structure from JSON
            images = json_data.get('images', [])
            gltf_textures = json_data.get('textures', [])
            materials = json_data.get('materials', [])
            buffer_views = json_data.get('bufferViews', [])
            
            print(f"[fal.ai] Found {len(images)} images in GLB")
            
            if len(images) == 0:
                print(f"[fal.ai] No images found in GLB")
                return textures
            
            # Identify which images are used for what
            image_usage = {}
            
            for mat in materials:
                pbr = mat.get('pbrMetallicRoughness', {})
                
                # Base color texture
                base_color = pbr.get('baseColorTexture', {})
                if 'index' in base_color:
                    tex_idx = base_color['index']
                    if tex_idx < len(gltf_textures):
                        img_idx = gltf_textures[tex_idx].get('source')
                        if img_idx is not None:
                            image_usage[img_idx] = 'color'
                
                # Metallic-Roughness texture (COMBINED)
                mr_tex = pbr.get('metallicRoughnessTexture', {})
                if 'index' in mr_tex:
                    tex_idx = mr_tex['index']
                    if tex_idx < len(gltf_textures):
                        img_idx = gltf_textures[tex_idx].get('source')
                        if img_idx is not None:
                            image_usage[img_idx] = 'metallic_roughness'
                
                # Normal map
                normal = mat.get('normalTexture', {})
                if 'index' in normal:
                    tex_idx = normal['index']
                    if tex_idx < len(gltf_textures):
                        img_idx = gltf_textures[tex_idx].get('source')
                        if img_idx is not None:
                            image_usage[img_idx] = 'normal'
            
            # Extract each image ONE AT A TIME (memory efficient)
            for i, image in enumerate(images):
                try:
                    buffer_view_idx = image.get('bufferView')
                    mime_type = image.get('mimeType', 'image/png')
                    name = image.get('name', f'texture_{i}')
                    
                    if buffer_view_idx is None:
                        continue
                    
                    buffer_view = buffer_views[buffer_view_idx]
                    offset = buffer_view.get('byteOffset', 0)
                    length = buffer_view['byteLength']
                    
                    # Seek to image data and read ONLY this image
                    f.seek(bin_data_start + offset)
                    image_data = f.read(length)
                    
                    print(f"[fal.ai] Processing image {i}: {name} ({length / 1024:.1f} KB)")
                    
                    # Get usage type
                    usage = image_usage.get(i)
                    
                    # Handle combined metallic-roughness texture
                    if usage == 'metallic_roughness':
                        split_result = _split_metallic_roughness(image_data, tex_dir, name)
                        if split_result:
                            textures['metalness'] = split_result.get('metalness')
                            textures['roughness'] = split_result.get('roughness')
                            print(f"[fal.ai] Split metallic-roughness into separate maps")
                        # Free memory
                        del image_data
                        continue
                    
                    # Save regular texture
                    ext = '.png' if 'png' in mime_type else '.jpg'
                    image_filename = f"{name}{ext}".replace(' ', '_')
                    image_path = os.path.join(tex_dir, image_filename)
                    
                    with open(image_path, 'wb') as img_file:
                        img_file.write(image_data)
                    
                    # Free memory immediately
                    del image_data
                    
                    print(f"[fal.ai] Saved: {image_filename} (usage: {usage})")
                    
                    # Map to texture type
                    if usage == 'color':
                        textures['color'] = image_path
                    elif usage == 'normal':
                        textures['normal'] = image_path
                    elif 'color' not in textures:
                        textures['color'] = image_path
                            
                except Exception as e:
                    print(f"[fal.ai] Error extracting image {i}: {e}")
                    
    except Exception as e:
        print(f"[fal.ai] Error parsing GLB file: {e}")
        import traceback
        traceback.print_exc()
    
    print(f"[fal.ai] Extracted textures: {textures}")
    return textures


def _split_metallic_roughness(image_data: bytes, output_dir: str, base_name: str) -> Optional[Dict[str, str]]:
    """
    Split a combined metallic-roughness texture into individual grayscale maps.
    
    glTF spec: metallicRoughnessTexture stores:
    - Blue channel = Metallic
    - Green channel = Roughness
    
    Args:
        image_data: Raw PNG/JPG image bytes
        output_dir: Where to save the split textures
        base_name: Base filename
        
    Returns:
        Dictionary with 'metalness' and 'roughness' file paths
    """
    import struct
    import zlib
    
    metallic_path = os.path.join(output_dir, f"{base_name}_metallic.png")
    roughness_path = os.path.join(output_dir, f"{base_name}_roughness.png")
    
    try:
        # Method 1: Try PIL (best quality)
        try:
            from PIL import Image
            import io
            
            print(f"[fal.ai] Using PIL to split textures...")
            
            img = Image.open(io.BytesIO(image_data))
            
            # Convert to RGB if needed
            if img.mode == 'RGBA':
                r, g, b, a = img.split()
            elif img.mode == 'RGB':
                r, g, b = img.split()
            else:
                img = img.convert('RGB')
                r, g, b = img.split()
            
            # Blue channel = Metallic, Green channel = Roughness
            b.save(metallic_path)  # Metallic from Blue
            g.save(roughness_path)  # Roughness from Green
            
            print(f"[fal.ai] PIL split successful!")
            print(f"[fal.ai]   Metallic: {metallic_path}")
            print(f"[fal.ai]   Roughness: {roughness_path}")
            
            return {
                'metalness': metallic_path,
                'roughness': roughness_path
            }
            
        except ImportError as e:
            print(f"[fal.ai] PIL not available: {e}")
            
        # Method 2: Pure Python PNG channel extraction (no dependencies)
        print(f"[fal.ai] Using pure Python PNG extraction...")
        
        # Check if it's a PNG
        if image_data[:8] == b'\x89PNG\r\n\x1a\n':
            result = _split_png_channels_pure_python(image_data, metallic_path, roughness_path)
            if result:
                return result
        
        # Method 3: Save combined and warn user
        print(f"[fal.ai] Could not split texture, saving combined version")
        combined_path = os.path.join(output_dir, f"{base_name}_metallic_roughness.png")
        with open(combined_path, 'wb') as f:
            f.write(image_data)
        
        return {
            'metalness': combined_path,
            'roughness': combined_path
        }
            
    except Exception as e:
        print(f"[fal.ai] Error splitting metallic-roughness: {e}")
        import traceback
        traceback.print_exc()
        return None


def _split_png_channels_pure_python(png_data: bytes, metallic_path: str, roughness_path: str) -> Optional[Dict[str, str]]:
    """
    Split PNG into channels using pure Python (no PIL needed).
    Creates separate grayscale PNGs for metallic (blue) and roughness (green) channels.
    """
    import struct
    import zlib
    
    try:
        # Parse PNG
        pos = 8  # Skip signature
        width = height = 0
        bit_depth = color_type = 0
        compressed_data = b''
        
        while pos < len(png_data):
            chunk_len = struct.unpack('>I', png_data[pos:pos+4])[0]
            chunk_type = png_data[pos+4:pos+8]
            chunk_data = png_data[pos+8:pos+8+chunk_len]
            pos += 12 + chunk_len  # length + type + data + crc
            
            if chunk_type == b'IHDR':
                width, height, bit_depth, color_type = struct.unpack('>IIBB', chunk_data[:10])
                print(f"[fal.ai] PNG: {width}x{height}, depth={bit_depth}, type={color_type}")
            elif chunk_type == b'IDAT':
                compressed_data += chunk_data
            elif chunk_type == b'IEND':
                break
        
        if not compressed_data or width == 0:
            return None
        
        # Decompress
        raw_data = zlib.decompress(compressed_data)
        
        # Parse pixel data (assuming RGB or RGBA, 8-bit)
        channels = 4 if color_type == 6 else 3  # RGBA or RGB
        row_size = 1 + width * channels  # +1 for filter byte
        
        metallic_pixels = []
        roughness_pixels = []
        
        for y in range(height):
            row_start = y * row_size + 1  # Skip filter byte
            for x in range(width):
                pixel_start = row_start + x * channels
                # r = raw_data[pixel_start]
                g = raw_data[pixel_start + 1]  # Green = Roughness
                b = raw_data[pixel_start + 2]  # Blue = Metallic
                metallic_pixels.append(b)
                roughness_pixels.append(g)
        
        # Create grayscale PNGs
        _write_grayscale_png(metallic_path, width, height, metallic_pixels)
        _write_grayscale_png(roughness_path, width, height, roughness_pixels)
        
        print(f"[fal.ai] Pure Python split successful!")
        return {
            'metalness': metallic_path,
            'roughness': roughness_path
        }
        
    except Exception as e:
        print(f"[fal.ai] Pure Python PNG parsing failed: {e}")
        return None


def _write_grayscale_png(filepath: str, width: int, height: int, pixels: list) -> None:
    """Write a grayscale PNG file."""
    import struct
    import zlib
    
    def make_chunk(chunk_type: bytes, data: bytes) -> bytes:
        chunk = chunk_type + data
        crc = zlib.crc32(chunk) & 0xffffffff
        return struct.pack('>I', len(data)) + chunk + struct.pack('>I', crc)
    
    # PNG signature
    png = b'\x89PNG\r\n\x1a\n'
    
    # IHDR chunk
    ihdr_data = struct.pack('>IIBBBBB', width, height, 8, 0, 0, 0, 0)  # 8-bit grayscale
    png += make_chunk(b'IHDR', ihdr_data)
    
    # IDAT chunk (image data)
    raw_data = b''
    for y in range(height):
        raw_data += b'\x00'  # Filter byte (none)
        for x in range(width):
            raw_data += bytes([pixels[y * width + x]])
    
    compressed = zlib.compress(raw_data, 9)
    png += make_chunk(b'IDAT', compressed)
    
    # IEND chunk
    png += make_chunk(b'IEND', b'')
    
    with open(filepath, 'wb') as f:
        f.write(png)
