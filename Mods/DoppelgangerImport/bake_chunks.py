"""
Bake the Digi-Jack "chunk" mask textures.

TPS's M_DigiJack_Master (compiled, graph stripped) references exactly three
effect textures, all BL2 base-game assets: FX_Shared_Fire.Textures.
Fire_Tile_Dif (fire/smoke noise), FX_CharacterAbilities.Textures.
FastTravel_Enter_LUT (a 128x128 random-BLOCK noise -- the "digital chunks")
and FX_Shared_Digistruct.Textures.GrainyScanLines. The chunky digistruct look
is blocky noise clustered by the fire noise, thresholded hard, striped by the
scanlines. BL2's Master_Player welds that band to a world-space plane; to put
it over the whole body it goes through the shader's pattern overlay layer,
which paints whatever texture it is given -- so the band's look is baked
here into a mask texture the layer can tint cyan and scroll.

Usage:  python bake_chunks.py <textures dir with umodel exports>
Writes Tex_DigiJack_Chunks_{A,B,C}.png/.dds (sparse/medium/dense) + a sheet.
"""
import os
import sys

import numpy as np
from PIL import Image

root = sys.argv[1] if len(sys.argv) > 1 else "."
os.chdir(root)
N = 512
fire = np.asarray(Image.open("Startup/Texture2D/Fire_Tile_Dif.png").convert("L").resize((N, N), Image.BILINEAR)).astype(float) / 255
lut = np.asarray(Image.open("WillowGame/Texture2D/FastTravel_Enter_LUT.png").convert("L").resize((N, N), Image.NEAREST)).astype(float) / 255
lut = (lut - lut.min()) / (lut.max() - lut.min())
scan = np.asarray(Image.open("WillowGame/Texture2D/GrainyScanLines.png").convert("L")).astype(float) / 255
scan = np.tile(scan, (N // scan.shape[0] + 1, N // scan.shape[1] + 1))[:N, :N]


def bake(name, fire_t, lut_t, scan_strength):
    chunks = ((fire > fire_t) & (lut > lut_t)).astype(float)
    striped = chunks * (1.0 - scan_strength * (1.0 - scan))
    img = (np.clip(striped, 0, 1) * 255).astype(np.uint8)
    im = Image.fromarray(np.stack([img, img, img], axis=-1), "RGB")
    im.save(f"{name}.png")
    im.save(f"{name}.tga")
    try:
        im.save(f"{name}.dds")            # uncompressed; Pillow's DXT1 encoder heap-faults
    except Exception as e:  # noqa: BLE001
        print("dds save failed:", e)
    print(f"{name}: coverage {chunks.mean() * 100:.0f}%")
    return im


a = bake("Tex_DigiJack_Chunks_A", 0.55, 0.45, 0.6)   # sparse
b = bake("Tex_DigiJack_Chunks_B", 0.45, 0.40, 0.6)   # medium
c = bake("Tex_DigiJack_Chunks_C", 0.35, 0.35, 0.5)   # dense
sheet = Image.new("RGB", (N * 3 + 20, N), (40, 40, 40))
for i, im in enumerate((a, b, c)):
    sheet.paste(im, (i * (N + 10), 0))
sheet.save("chunks_sheet.png")
print("sheet saved;", [f for f in os.listdir(".") if f.startswith("Tex_")])
