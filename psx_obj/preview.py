"""Per-area painter's algorithm with a 320x240 color buffer."""

from dataclasses import dataclass
from fractions import Fraction
import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Vector

areas = {}
W, H = 320, 240


def active(context):
    return context.area is not None and context.area.as_pointer() in areas


def invalidate(*args):
    for cache in areas.values():
        cache.pop("key", None)


def stop(*args):
    for cache in areas.values():
        bpy.types.SpaceView3D.draw_handler_remove(cache["handle"], "WINDOW")
    areas.clear()
    playbacks.clear()
    for window in bpy.context.window_manager.windows:
        for view in window.screen.areas:
            if view.type == "VIEW_3D":
                view.tag_redraw()


def toggle(context):
    area = context.area.as_pointer()
    if active(context):
        bpy.types.SpaceView3D.draw_handler_remove(areas.pop(area)["handle"], "WINDOW")
    else:
        handle = bpy.types.SpaceView3D.draw_handler_add(
            draw, (area,), "WINDOW", "POST_PIXEL"
        )
        areas[area] = {"handle": handle, "scale": 1.0}
    context.area.tag_redraw()


def display_shader():
    interface = gpu.types.GPUStageInterfaceInfo("psx_uv")
    interface.smooth("VEC2", "uv")
    info = gpu.types.GPUShaderCreateInfo()
    info.push_constant("VEC2", "extent")
    info.push_constant("INT", "quantized")
    info.push_constant("INT", "crt")
    info.push_constant("INT", "field")
    info.vertex_in(0, "VEC2", "pos")
    info.vertex_out(interface)
    info.sampler(0, "FLOAT_2D", "sourceTex")
    info.fragment_out(0, "VEC4", "resultColor")
    info.vertex_source("void main(){uv=pos/extent*0.5+0.5; gl_Position=vec4(pos,0,1);}")
    info.fragment_source("""
    void main(){
        if(any(lessThan(uv,vec2(0))) || any(greaterThanEqual(uv,vec2(1)))){resultColor=vec4(0,0,0,1);return;}
        ivec2 p=ivec2(uv*vec2(textureSize(sourceTex,0)));
        vec3 rgb=texelFetch(sourceTex,p,0).rgb;

        const float d[16]=float[16](-4,0,-3,1,2,-2,3,-1,-3,1,-4,0,3,-1,2,-2);
        float bias=d[(3-(p.y&3))*4+(p.x&3)];
        if(quantized==0) rgb=floor(clamp(rgb*255.0+bias,0.0,255.0)/8.0)/31.0;
        if(crt==1 && (p.y&1)==0) rgb*=0.77;
        if(field>=0 && (p.y&1)==field) rgb*=0.45;
        resultColor=vec4(rgb,1.0);
    }""")
    return gpu.shader.create_from_info(info)


def extent(context):
    ratio = context.region.width * H / (context.region.height * W)
    return min(1, 1 / ratio), min(1, ratio)


@dataclass(frozen=True, slots=True)
class Frame:
    tick: float
    camera: bool
    resolution: tuple
    view: tuple
    projection: tuple
    light: tuple
    ambient: float
    fog: float
    sky: tuple
    rows: tuple


def pieces(mesh):
    packets = mesh.attributes.get("psx_packet")
    for tri in mesh.loop_triangles:
        face = mesh.polygons[tri.polygon_index]
        if packets and face.loop_total == 4:
            if (
                tri.index != 0
                and mesh.loop_triangles[tri.index - 1].polygon_index == face.index
            ):
                continue
            a, b, c, d = face.vertices
            yield (a, b, d), face
            yield (d, b, c), face
        else:
            yield tuple(tri.vertices), tri


def snapshot(context, camera=False, *, textured=None):
    if textured is None:
        textured = not camera
    from .ui import color
    from .hierarchy import morph_normals

    scene = context.scene

    sun = Vector(scene.psx_light).normalized()
    deps = context.evaluated_depsgraph_get()
    tint = (1, 1, 1)
    if scene.psx_tod_light:
        light_obj = scene.psx_tod_light.evaluated_get(deps)
        sun = light_obj.matrix_world.to_quaternion() @ Vector((0, 0, 1))
        tint = tuple(light_obj.color[:3])
    if camera:
        if not scene.camera:
            raise ValueError("Choose a scene camera")
        obj_camera = scene.camera.evaluated_get(deps)
        view = obj_camera.matrix_world.normalized().inverted_safe()
        projection = obj_camera.calc_matrix_camera(deps, x=W, y=H)
        sx = sy = 1
    else:
        view = context.region_data.view_matrix
        projection = context.region_data.window_matrix
        sx, sy = extent(context)
    rows = []
    for source in context.visible_objects:
        if source.type != "MESH":
            continue
        obj = source.evaluated_get(deps)
        normals = morph_normals(obj)
        matrix = view @ obj.matrix_world
        normal = obj.matrix_world.to_3x3().inverted_safe().transposed()
        coords = [matrix @ v.co for v in obj.data.vertices]
        for indices, tri in pieces(obj.data):
            points = [coords[i] for i in indices]
            clip = [projection @ p.to_4d() for p in points]
            if any(p.w <= 0 or p.z < -p.w for p in clip):
                continue
            xy = [
                (
                    round((p.x / p.w / sx + 1) * W / 2),
                    round((p.y / p.w / sy + 1) * H / 2),
                )
                for p in clip
            ]
            depth = -sum(p.z for p in points) / 3
            fog = max(0, min(1, depth / scene.psx_fog))
            direction = tri.normal
            if normals:
                loops = tri.loop_indices if hasattr(tri, "loop_indices") else tri.loops
                direction = sum((normals[i] for i in loops), Vector()).normalized()
            light = scene.psx_ambient + max(
                0, (normal @ direction).normalized().dot(sun)
            )
            rgb = color(obj, tri.material_index)
            shaded = tuple(
                c * light * t * (1 - fog) + bg * fog
                for c, t, bg in zip(rgb, tint, scene.psx_sky)
            )
            row = (depth, tuple(xy), shaded)
            rows.append(row if not textured else (*row, *surface(obj, tri, indices)))
    rows.sort(key=lambda row: row[0], reverse=True)
    return Frame(
        scene.frame_current_final,
        camera,
        (W, H),
        tuple(map(tuple, view)),
        tuple(map(tuple, projection)),
        tuple(sun),
        scene.psx_ambient,
        scene.psx_fog,
        tuple(scene.psx_sky),
        tuple(rows),
    )


def raster(rows, sky):
    import numpy as np

    image = np.ones((H, W, 4), dtype=np.float32)
    image[:, :, :3] = sky
    for _, points, rgb in rows:
        edges = list(zip(points, points[1:] + points[:1]))
        ys = [y for x, y in points]
        for y in range(max(0, min(ys)), min(H, max(ys))):
            hits = [
                x + (y + 0.5 - a) * (u - x) / (b - a)
                for (x, a), (u, b) in edges
                if min(a, b) <= y < max(a, b)
            ]
            if hits:
                left, right = sorted(hits)
                lo = max(0, int(np.ceil(left - 0.5)))
                hi = min(W, int(np.ceil(right - 0.5)))
                if lo < hi:
                    image[y, lo:hi, :3] = rgb
    return image


def camera_page(name):
    import numpy as np

    image = bpy.data.images.get(name)
    if image is None:
        raise ValueError(f"Camera texture missing: {name}")
    indexed = image.get("bof3_page")
    if indexed is not None:
        if not isinstance(indexed, str) or len(indexed) != 65600:
            raise ValueError("Refresh the AREA texture before rendering")
        return bytes([4]) + bytes.fromhex(indexed)
    w, h = image.size
    if not w or not h or w * h > 16_777_216 or image.channels != 4:
        raise ValueError(f"Expected an RGBA image up to 16 megapixels: {name}")
    pixels = np.empty(w * h * 4, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    axis = np.arange(256) + 0.5
    rgba = pixels.reshape(h, w, 4)[::-1][
        np.ix_((axis * h / 256).astype(int), (axis * w / 256).astype(int))
    ]
    rgb = np.rint(np.clip(rgba[:, :, :3], 0, 1) * 31).astype("<u2")
    words = rgb[:, :, 0] | (rgb[:, :, 1] << 5) | (rgb[:, :, 2] << 10)
    words[words == 0] = 0x8000
    words[rgba[:, :, 3] < 0.5] = 0
    return bytes([16]) + words.astype("<u2").tobytes()


def camera_frame(context):
    from .ui import _native

    if _native is None:
        raise ValueError("Camera output requires the native library")
    frame = snapshot(context, True, textured=True)
    return _native.frame(frame.rows, frame.sky, camera_page)


def rgba(words):
    import numpy as np

    pixels = np.ones((H, W, 4), dtype=np.float32)
    for i in range(3):
        pixels[:, :, i] = ((words[::-1] >> (5 * i)) & 31) / 31
    return pixels


def draw(area):
    context = bpy.context
    if (
        not active(context)
        or context.area.as_pointer() != area
        or not context.region_data
    ):
        return
    cache = areas[area]
    camera = context.scene.psx_camera_preview
    key = (
        camera,
        context.scene.as_pointer(),
        context.view_layer.as_pointer(),
        context.scene.frame_current_final,
        tuple(map(tuple, context.region_data.perspective_matrix)),
        extent(context),
        tuple(o.as_pointer() for o in context.visible_objects),
        tuple(context.scene.psx_sky),
        context.scene.psx_fog,
        context.scene.psx_ambient,
        tuple(context.scene.psx_light),
    )
    if cache.get("key") != key:
        try:
            if camera:
                cache["words"] = camera_frame(context)
                pixels = rgba(cache["words"])
                data = gpu.types.Buffer("FLOAT", pixels.size, pixels.ravel())
                cache["texture"] = gpu.types.GPUTexture(
                    (W, H), format="RGBA32F", data=data
                )
            else:
                cache.pop("words", None)
                frame = snapshot(context)
                cache["texture"] = interactive(frame, cache)
        except (ValueError, RuntimeError) as exc:
            cache["error"] = str(exc)
            return
        cache.pop("error", None)
        cache["key"] = key
    if "shader" not in cache:
        cache["shader"] = display_shader()
        cache["batch"] = batch_for_shader(
            cache["shader"], "TRI_STRIP", {"pos": [(-1, -1), (1, -1), (-1, 1), (1, 1)]}
        )
    shader = cache["shader"]
    shader.bind()
    shader.uniform_float("extent", tuple(x * cache["scale"] for x in extent(context)))
    shader.uniform_int("quantized", int(camera))
    shader.uniform_int("crt", int(context.scene.psx_crt))
    shader.uniform_int("field", display(context.scene)["field"])
    shader.uniform_sampler("sourceTex", cache["texture"])
    cache["batch"].draw(shader)


def surface(obj, tri, indices):
    mesh = obj.data
    uv = mesh.uv_layers.get("PSX UV") or mesh.uv_layers.active
    if not uv or tri.material_index >= len(obj.material_slots):
        return None, ()
    mat = obj.material_slots[tri.material_index].material
    if not mat or not mat.node_tree:
        return None, ()
    image = next(
        (n.image for n in mat.node_tree.nodes if n.type == "TEX_IMAGE" and n.image),
        None,
    )
    if not image:
        return None, ()
    loops = tri.loop_indices if hasattr(tri, "loop_indices") else tri.loops
    lookup = {mesh.loops[i].vertex_index: tuple(uv.data[i].uv) for i in loops}
    return image.name, tuple(lookup[i] for i in indices)


def affine_shader():
    vary = gpu.types.GPUStageInterfaceInfo("psx_affine")
    vary.smooth("VEC2", "texcoord")
    vary.smooth("VEC3", "tint")
    info = gpu.types.GPUShaderCreateInfo()
    info.vertex_in(0, "VEC2", "screen")
    info.vertex_in(1, "VEC2", "coords")
    info.vertex_in(2, "VEC3", "colorIn")
    info.vertex_out(vary)
    info.fragment_out(0, "VEC4", "resultColor")
    info.sampler(0, "FLOAT_2D", "atlas")
    info.push_constant("INT", "textured")
    info.vertex_source("""
    void main(){
        texcoord=coords;
        tint=colorIn;
        gl_Position=vec4(screen/vec2(160.0,120.0)-1.0,0.0,1.0);
    }""")
    info.fragment_source("""
    void main(){
        vec4 c=vec4(1);
        if(textured!=0){
            ivec2 size=textureSize(atlas,0);
            c=texelFetch(atlas,ivec2(fract(texcoord)*vec2(size)),0);
            if(c.a<0.5) discard;
        }
        resultColor=vec4(c.rgb*tint,1);
    }""")
    return gpu.shader.create_from_info(info)


def interactive(frame, cache):
    from itertools import groupby

    if "affine" not in cache:
        cache["affine"] = affine_shader()
        cache["fallback"] = gpu.types.GPUTexture((1, 1))
    shader = cache["affine"]
    target = gpu.types.GPUTexture((W, H), format="RGBA32F")
    buffer = gpu.types.GPUFrameBuffer(color_slots=(target,))
    viewport = gpu.state.viewport_get()
    blend = gpu.state.blend_get()
    depth = gpu.state.depth_test_get()
    try:
        with buffer.bind():
            gpu.state.viewport_set(0, 0, W, H)
            gpu.state.blend_set("NONE")
            gpu.state.depth_test_set("NONE")
            buffer.clear(color=(*frame.sky, 1))
            for name, group in groupby(frame.rows, key=lambda row: row[3]):
                image = bpy.data.images.get(name) if name else None
                tex = gpu.texture.from_image(image) if image else cache["fallback"]
                attrs = {"screen": [], "coords": [], "colorIn": []}
                for _, xy, rgb, _, uv in group:
                    attrs["screen"].extend(xy)
                    attrs["coords"].extend(uv or ((0, 0),) * 3)
                    attrs["colorIn"].extend([rgb] * 3)
                shader.bind()
                shader.uniform_int("textured", int(image is not None))
                shader.uniform_sampler("atlas", tex)
                batch_for_shader(shader, "TRIS", attrs).draw(shader)
    finally:
        gpu.state.viewport_set(*viewport)
        gpu.state.blend_set(blend)
        gpu.state.depth_test_set(depth)
    return target


def cadence(scene):
    return Fraction(50) if scene.psx_region == "PAL" else Fraction(60000, 1001)


def timeline_rate(scene):
    return Fraction(scene.render.fps) / Fraction(str(round(scene.render.fps_base, 6)))


def display(scene):
    time = Fraction(str(scene.frame_current_final - scene.frame_start)) / timeline_rate(
        scene
    )
    rate = cadence(scene)
    number = int(time * rate // 1)
    return dict(
        region=scene.psx_region,
        active=[W, H],
        field_rate=str(rate),
        seconds=str(time),
        interlaced=scene.psx_interlace,
        field=number % 2 if scene.psx_interlace else -1,
    )


playbacks = {}


def crossings(scene, start, end, wrap=False):
    markers = sorted(
        (m.frame, m.name[4:])
        for m in scene.timeline_markers
        if m.name.startswith("PSX:") and m.name[4:]
    )
    ranges = (
        [(start, scene.frame_end), (scene.frame_start - 1, end)]
        if wrap
        else [(start, end)]
    )
    return [label for a, b in ranges for frame, label in markers if a < frame <= b]


def begin_playback(scene, *args):
    playbacks[scene.as_pointer()] = {"frame": scene.frame_current_final, "counts": {}}


def end_playback(scene, *args):
    playbacks.pop(scene.as_pointer(), None)


def observe_playback(scene, *args):
    state = playbacks.get(scene.as_pointer())
    if not state:
        return
    start = state["frame"]
    end = scene.frame_current_final
    state["frame"] = end
    state["events"] = []
    if getattr(bpy.context.screen, "is_scrubbing", False):
        return
    wrap = start == scene.frame_end and end == scene.frame_start
    for label in crossings(scene, start, end, wrap):
        counts = state["counts"]
        counts[label] = counts.get(label, 0) + 1
        state["events"].append(label)
