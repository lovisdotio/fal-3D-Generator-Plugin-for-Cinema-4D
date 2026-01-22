#!/usr/bin/env python3
"""
Split Metallic-Roughness Texture Tool
=====================================
Splits a combined metallic-roughness texture (glTF format) into separate maps.

glTF spec:
- Green channel = Roughness
- Blue channel = Metallic

Usage:
    python split_texture.py <path_to_texture.png>
    
Or just drag & drop the texture file onto this script.

Requires: Pillow (pip install Pillow)
"""

import sys
import os

def split_texture(input_path):
    """Split metallic-roughness texture into separate maps"""
    try:
        from PIL import Image
    except ImportError:
        print("ERROR: Pillow not installed!")
        print("Run: pip install Pillow")
        return False
    
    if not os.path.exists(input_path):
        print(f"ERROR: File not found: {input_path}")
        return False
    
    print(f"Loading: {input_path}")
    
    try:
        img = Image.open(input_path)
        print(f"Image size: {img.size[0]}x{img.size[1]}")
        
        # Convert to RGB if needed
        if img.mode == 'RGBA':
            r, g, b, a = img.split()
        elif img.mode == 'RGB':
            r, g, b = img.split()
        else:
            img = img.convert('RGB')
            r, g, b = img.split()
        
        # Get output paths
        folder = os.path.dirname(input_path) if os.path.dirname(input_path) else "."
        base_name = os.path.splitext(os.path.basename(input_path))[0]
        
        metallic_path = os.path.join(folder, f"{base_name}_metallic.png")
        roughness_path = os.path.join(folder, f"{base_name}_roughness.png")
        
        # Save channels
        # Blue channel = Metallic
        b.save(metallic_path)
        print(f"Saved: {metallic_path}")
        
        # Green channel = Roughness  
        g.save(roughness_path)
        print(f"Saved: {roughness_path}")
        
        print("Done!")
        return True
        
    except Exception as e:
        print(f"ERROR: {e}")
        import traceback
        traceback.print_exc()
        return False

def main():
    # Check if called with arguments (from C4D) or interactively
    interactive = len(sys.argv) <= 1
    
    if interactive:
        print("=" * 50)
        print("Split Metallic-Roughness Texture")
        print("=" * 50)
        print()
        print("Drag & drop a texture file onto this script,")
        print("or enter the path manually:")
        print()
        input_path = input("Path to texture: ").strip().strip('"')
    else:
        input_path = sys.argv[1]
    
    if input_path:
        success = split_texture(input_path)
        exit_code = 0 if success else 1
    else:
        print("No file specified.")
        exit_code = 1
    
    # Only wait for input in interactive mode
    if interactive:
        print()
        input("Press Enter to exit...")
    
    sys.exit(exit_code)

if __name__ == "__main__":
    main()
