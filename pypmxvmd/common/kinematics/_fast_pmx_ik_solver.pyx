# cython: language_level=3
# cython: boundscheck=False
# cython: wraparound=False
# cython: cdivision=True
# cython: initializedcheck=False
# cython: nonecheck=False
# cython: infer_types=True

from cpython.object cimport PyObject, PyTypeObject
from cpython.ref cimport Py_INCREF, Py_XDECREF
from cpython.tuple cimport PyTuple_New, PyTuple_SET_ITEM
from cpython.float cimport PyFloat_FromDouble
from libc.math cimport (
    acos as c_acos,
    asin as c_asin,
    atan2 as c_atan2,
    cos as c_cos,
    fabs as c_fabs,
    fmax as c_fmax,
    fmin as c_fmin,
    hypot as c_hypot,
    nearbyint as c_nearbyint,
    sin as c_sin,
    sqrt as c_sqrt,
)
from libc.stdlib cimport calloc, free, malloc
from libc.string cimport memset

include "pmx_ik_solver.py"

from .pmx_ik_solver import PmxIkResult as PmxIkResult

cdef double _C_EPS = 1e-12
cdef double _C_EPS_SQ = 1e-24
cdef double _C_PI = 3.14159265358979323846
cdef double _C_TAU = 6.28318530717958647692
cdef double _C_INV_TAU = 1.0 / 6.28318530717958647692
cdef double _C_NORM_SQ_MIN = 1e-100
cdef double _C_NORM_SQ_MAX = 1e100

cdef int _FLAG_INHERIT_ROT = 1
cdef int _FLAG_INHERIT_TRANS = 2
cdef int _FLAG_INHERIT_LOCAL = 4
cdef int _FLAG_FIXED_AXIS = 8

cdef int _REASON_ITERATION_LIMIT = 0
cdef int _REASON_STALLED = 1
cdef int _REASON_CONVERGED = 2


ctypedef struct Vec3C:
    double x
    double y
    double z


ctypedef struct QuatC:
    double x
    double y
    double z
    double w


ctypedef struct _NativeBoneNode:
    int pmx_index
    int parent_local
    int inherit_local_idx
    int flags
    double inherit_ratio
    Vec3C rest_offset
    Vec3C position
    Vec3C unit_fixed_axis


ctypedef struct _NativeIkLink:
    int bone_local
    int has_limits
    int movable_count
    int single_axis
    int update_offset
    int update_len
    Vec3C limit_min
    Vec3C limit_max


cdef inline Vec3C _vec3_make(double x, double y, double z) noexcept nogil:
    cdef Vec3C v
    v.x = x
    v.y = y
    v.z = z
    return v


cdef inline QuatC _quat_make(double x, double y, double z, double w) noexcept nogil:
    cdef QuatC q
    q.x = x
    q.y = y
    q.z = z
    q.w = w
    return q


cdef inline QuatC _quat_identity() noexcept nogil:
    return _quat_make(0.0, 0.0, 0.0, 1.0)


cdef inline Vec3C _vec3_add(Vec3C a, Vec3C b) noexcept nogil:
    return _vec3_make(a.x + b.x, a.y + b.y, a.z + b.z)


cdef inline Vec3C _vec3_sub(Vec3C a, Vec3C b) noexcept nogil:
    return _vec3_make(a.x - b.x, a.y - b.y, a.z - b.z)


cdef inline Vec3C _vec3_scale(Vec3C v, double s) noexcept nogil:
    return _vec3_make(v.x * s, v.y * s, v.z * s)


cdef inline double _vec3_dot(Vec3C a, Vec3C b) noexcept nogil:
    return a.x * b.x + a.y * b.y + a.z * b.z


cdef inline Vec3C _vec3_cross(Vec3C a, Vec3C b) noexcept nogil:
    return _vec3_make(
        a.y * b.z - a.z * b.y,
        a.z * b.x - a.x * b.z,
        a.x * b.y - a.y * b.x,
    )


cdef inline double _vec3_dist_sq(Vec3C a, Vec3C b) noexcept nogil:
    cdef double dx = a.x - b.x
    cdef double dy = a.y - b.y
    cdef double dz = a.z - b.z
    return dx * dx + dy * dy + dz * dz


cdef inline QuatC _quat_conj(QuatC q) noexcept nogil:
    return _quat_make(-q.x, -q.y, -q.z, q.w)


cdef inline Vec3C _vec3_unit(Vec3C v, int *err) noexcept nogil:
    cdef double norm_sq = v.x * v.x + v.y * v.y + v.z * v.z
    cdef double inv
    if norm_sq == 0.0:
        err[0] = 1
        return _vec3_make(0.0, 0.0, 0.0)
    if _C_NORM_SQ_MIN < norm_sq < _C_NORM_SQ_MAX:
        inv = 1.0 / c_sqrt(norm_sq)
    else:
        inv = 1.0 / c_hypot(c_hypot(v.x, v.y), v.z)
    return _vec3_make(v.x * inv, v.y * inv, v.z * inv)


cdef inline QuatC _quat_unit(QuatC q, int *err) noexcept nogil:
    cdef double norm_sq = q.x * q.x + q.y * q.y + q.z * q.z + q.w * q.w
    cdef double inv
    if norm_sq == 0.0:
        err[0] = 2
        return _quat_identity()
    if _C_NORM_SQ_MIN < norm_sq < _C_NORM_SQ_MAX:
        inv = 1.0 / c_sqrt(norm_sq)
    else:
        inv = 1.0 / c_hypot(c_hypot(q.x, q.y), c_hypot(q.z, q.w))
    return _quat_make(q.x * inv, q.y * inv, q.z * inv, q.w * inv)


cdef inline QuatC _quat_mul(QuatC left, QuatC right, int *err) noexcept nogil:
    cdef QuatC res
    res.x = left.w * right.x + left.x * right.w + left.y * right.z - left.z * right.y
    res.y = left.w * right.y - left.x * right.z + left.y * right.w + left.z * right.x
    res.z = left.w * right.z + left.x * right.y - left.y * right.x + left.z * right.w
    res.w = left.w * right.w - left.x * right.x - left.y * right.y - left.z * right.z
    return _quat_unit(res, err)


cdef inline Vec3C _quat_rotate(QuatC q, Vec3C v) noexcept nogil:
    cdef double tx = 2.0 * (q.y * v.z - q.z * v.y)
    cdef double ty = 2.0 * (q.z * v.x - q.x * v.z)
    cdef double tz = 2.0 * (q.x * v.y - q.y * v.x)
    return _vec3_make(
        v.x + q.w * tx + (q.y * tz - q.z * ty),
        v.y + q.w * ty + (q.z * tx - q.x * tz),
        v.z + q.w * tz + (q.x * ty - q.y * tx),
    )


cdef inline void _compose_c(
    Vec3C pt,
    QuatC pr,
    Vec3C lt,
    QuatC lr,
    Vec3C *out_t,
    QuatC *out_r,
    int *err,
) noexcept nogil:
    cdef double tx = 2.0 * (pr.y * lt.z - pr.z * lt.y)
    cdef double ty = 2.0 * (pr.z * lt.x - pr.x * lt.z)
    cdef double tz = 2.0 * (pr.x * lt.y - pr.y * lt.x)
    out_t.x = pt.x + lt.x + pr.w * tx + (pr.y * tz - pr.z * ty)
    out_t.y = pt.y + lt.y + pr.w * ty + (pr.z * tx - pr.x * tz)
    out_t.z = pt.z + lt.z + pr.w * tz + (pr.x * ty - pr.y * tx)
    out_r[0] = _quat_mul(pr, lr, err)


cdef inline QuatC _axis_angle_c(Vec3C axis, double angle) noexcept nogil:
    cdef double half = angle * 0.5
    cdef double s = c_sin(half)
    return _quat_make(axis.x * s, axis.y * s, axis.z * s, c_cos(half))


cdef inline QuatC _fixed_axis_unit_c(QuatC q, Vec3C unit_axis) noexcept nogil:
    cdef double proj = q.x * unit_axis.x + q.y * unit_axis.y + q.z * unit_axis.z
    cdef double length = c_hypot(proj, q.w)
    cdef double scale
    if length < _C_EPS:
        return _quat_identity()
    scale = proj / length
    return _quat_make(
        unit_axis.x * scale,
        unit_axis.y * scale,
        unit_axis.z * scale,
        q.w / length,
    )


cdef inline QuatC _euler_xyz_c(Vec3C angles) noexcept nogil:
    cdef double hx = angles.x * 0.5
    cdef double hy = angles.y * 0.5
    cdef double hz = angles.z * 0.5
    cdef double sx = c_sin(hx)
    cdef double cx = c_cos(hx)
    cdef double sy = c_sin(hy)
    cdef double cy = c_cos(hy)
    cdef double sz = c_sin(hz)
    cdef double cz = c_cos(hz)
    return _quat_make(
        cz * cy * sx - sz * sy * cx,
        cz * sy * cx + sz * cy * sx,
        sz * cy * cx - cz * sy * sx,
        cz * cy * cx + sz * sy * sx,
    )


cdef inline Vec3C _euler_angles_c(QuatC q, Vec3C prev) noexcept nogil:
    cdef double middle = 2.0 * (q.w * q.y - q.z * q.x)
    cdef double sign
    if c_fabs(middle) >= 1.0 - _C_EPS:
        sign = 1.0 if middle > 0.0 else -1.0
        return _vec3_make(
            2.0 * c_atan2(q.x, q.w) + sign * prev.z,
            sign * (_C_PI * 0.5),
            prev.z,
        )
    return _vec3_make(
        c_atan2(2.0 * (q.w * q.x + q.y * q.z), 1.0 - 2.0 * (q.x * q.x + q.y * q.y)),
        c_asin(middle),
        c_atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z)),
    )


cdef inline void _clamp_axis_c(
    double angle,
    double lower,
    double upper,
    double old,
    double *out_bounded,
    double *out_out_sq,
    double *out_chg_sq,
) noexcept nogil:
    cdef double near = angle + c_nearbyint((old - angle) * _C_INV_TAU) * _C_TAU
    cdef double middle = (lower + upper) * 0.5
    cdef double in_range = angle + c_nearbyint((middle - angle) * _C_INV_TAU) * _C_TAU
    cdef double near_out = lower - near
    cdef double range_out = lower - in_range
    cdef double chosen
    cdef double bounded
    cdef double d_out
    cdef double d_old

    if near - upper > near_out:
        near_out = near - upper
    if near_out < 0.0:
        near_out = 0.0

    if in_range - upper > range_out:
        range_out = in_range - upper
    if range_out < 0.0:
        range_out = 0.0

    if range_out < near_out or (
        range_out == near_out and c_fabs(in_range - old) < c_fabs(near - old)
    ):
        chosen = in_range
    else:
        chosen = near

    if chosen < lower:
        bounded = lower
    elif chosen > upper:
        bounded = upper
    else:
        bounded = chosen

    d_out = bounded - chosen
    d_old = bounded - old
    out_bounded[0] = bounded
    out_out_sq[0] = d_out * d_out
    out_chg_sq[0] = d_old * d_old


cdef inline Vec3C _limit_angles_c(
    QuatC q, Vec3C low, Vec3C high, Vec3C prev
) noexcept nogil:
    cdef Vec3C e = _euler_angles_c(q, prev)
    cdef double b0x, o0x, c0x
    cdef double b0y, o0y, c0y
    cdef double b0z, o0z, c0z
    cdef double b1x, o1x, c1x
    cdef double b1y, o1y, c1y
    cdef double b1z, o1z, c1z
    cdef double out0, chg0, out1, chg1
    cdef bint lex_less

    _clamp_axis_c(e.x, low.x, high.x, prev.x, &b0x, &o0x, &c0x)
    _clamp_axis_c(e.y, low.y, high.y, prev.y, &b0y, &o0y, &c0y)
    _clamp_axis_c(e.z, low.z, high.z, prev.z, &b0z, &o0z, &c0z)
    out0 = o0x + o0y + o0z
    chg0 = c0x + c0y + c0z

    _clamp_axis_c(e.x + _C_PI, low.x, high.x, prev.x, &b1x, &o1x, &c1x)
    _clamp_axis_c(_C_PI - e.y, low.y, high.y, prev.y, &b1y, &o1y, &c1y)
    _clamp_axis_c(e.z + _C_PI, low.z, high.z, prev.z, &b1z, &o1z, &c1z)
    out1 = o1x + o1y + o1z
    chg1 = c1x + c1y + c1z

    if out1 < out0:
        return _vec3_make(b1x, b1y, b1z)
    if out1 == out0:
        if chg1 < chg0:
            return _vec3_make(b1x, b1y, b1z)
        if chg1 == chg0:
            lex_less = (
                b1x < b0x
                or (b1x == b0x and (b1y < b0y or (b1y == b0y and b1z < b0z)))
            )
            if lex_less:
                return _vec3_make(b1x, b1y, b1z)
    return _vec3_make(b0x, b0y, b0z)


cdef inline QuatC _between_c(Vec3C first, Vec3C second, int *err) noexcept nogil:
    cdef Vec3C u = _vec3_unit(first, err)
    cdef Vec3C v = _vec3_unit(second, err)
    cdef double dot
    cdef Vec3C ortho
    if err[0] != 0:
        return _quat_identity()
    dot = _vec3_dot(u, v)
    if dot <= -1.0 + _C_EPS:
        if c_fabs(u.x) < 0.9:
            ortho = _vec3_unit(_vec3_make(0.0, u.z, -u.y), err)
        else:
            ortho = _vec3_unit(_vec3_make(-u.z, 0.0, u.x), err)
        return _quat_make(ortho.x, ortho.y, ortho.z, 0.0)
    return _quat_unit(
        _quat_make(
            u.y * v.z - u.z * v.y,
            u.z * v.x - u.x * v.z,
            u.x * v.y - u.y * v.x,
            1.0 + dot,
        ),
        err,
    )


cdef inline QuatC _slerp_identity_c(QuatC q, double weight, int *err) noexcept nogil:
    cdef QuatC n = _quat_unit(q, err)
    cdef double dot = n.w
    cdef double low
    cdef double high
    cdef double angle
    cdef double divisor
    if err[0] != 0:
        return _quat_identity()
    if dot < 0.0:
        n.x = -n.x
        n.y = -n.y
        n.z = -n.z
        n.w = -n.w
        dot = -dot
    if dot > 0.9995:
        low = 1.0 - weight
        high = weight
    else:
        angle = c_acos(dot)
        divisor = c_sin(angle)
        low = c_sin((1.0 - weight) * angle) / divisor
        high = c_sin(weight * angle) / divisor
    return _quat_unit(
        _quat_make(n.x * high, n.y * high, n.z * high, low + n.w * high),
        err,
    )


cdef inline Vec3C _hinge_c(
    Vec3C first,
    Vec3C second,
    Vec3C angles,
    int axis,
    Vec3C low,
    Vec3C high,
    double step,
) noexcept nogil:
    cdef Vec3C later = _vec3_make(
        0.0,
        angles.y if axis == 0 else 0.0,
        angles.z if axis < 2 else 0.0,
    )
    cdef Vec3C axis_vec = _vec3_make(
        1.0 if axis == 0 else 0.0,
        1.0 if axis == 1 else 0.0,
        1.0 if axis == 2 else 0.0,
    )
    cdef Vec3C direction = _quat_rotate(_euler_xyz_c(later), axis_vec)
    cdef Vec3C left = _vec3_sub(first, _vec3_scale(direction, _vec3_dot(first, direction)))
    cdef Vec3C right = _vec3_sub(second, _vec3_scale(direction, _vec3_dot(second, direction)))
    cdef double left_len = c_sqrt(left.x * left.x + left.y * left.y + left.z * left.z)
    cdef double right_len = c_sqrt(right.x * right.x + right.y * right.y + right.z * right.z)
    cdef double lr_dot
    cdef double delta
    cdef double cur_val
    cdef double low_val
    cdef double high_val
    cdef double clamped
    cdef Vec3C out

    if c_fmin(left_len, right_len) <= _C_EPS:
        return angles
    lr_dot = _vec3_dot(left, right)
    delta = c_atan2(_vec3_dot(direction, _vec3_cross(left, right)), lr_dot)
    if axis == 0:
        cur_val = angles.x
        low_val = low.x
        high_val = high.x
    elif axis == 1:
        cur_val = angles.y
        low_val = low.y
        high_val = high.y
    else:
        cur_val = angles.z
        low_val = low.z
        high_val = high.z

    if lr_dot < 0.0 and c_fabs(c_fabs(delta) - _C_PI) < _C_EPS:
        if high_val - cur_val >= cur_val - low_val:
            delta = c_fabs(delta)
        else:
            delta = -c_fabs(delta)

    clamped = c_fmin(high_val, c_fmax(low_val, cur_val + c_fmin(step, c_fmax(-step, delta))))
    out = angles
    if axis == 0:
        out.x = clamped
    elif axis == 1:
        out.y = clamped
    else:
        out.z = clamped
    return out


cdef inline void _compute_bone_c(
    int u,
    const _NativeBoneNode *nodes,
    const unsigned char *has_base,
    const Vec3C *base_trans,
    const QuatC *base_rot,
    const unsigned char *has_ik,
    const QuatC *ik_rot,
    Vec3C *local_trans,
    QuatC *local_rot,
    Vec3C *model_trans,
    QuatC *model_rot,
    int *err,
) noexcept nogil:
    cdef int parent_local = nodes[u].parent_local
    cdef int src = nodes[u].inherit_local_idx
    cdef int flags = nodes[u].flags
    cdef Vec3C parent_trans
    cdef QuatC parent_rot
    cdef Vec3C translation
    cdef QuatC rotation
    cdef Vec3C disp
    cdef QuatC inh_rot_src
    cdef QuatC inv_p
    cdef double ratio
    cdef Vec3C m_trans
    cdef QuatC m_rot

    if parent_local < 0:
        parent_trans = _vec3_make(0.0, 0.0, 0.0)
        parent_rot = _quat_identity()
    else:
        parent_trans = model_trans[parent_local]
        parent_rot = model_rot[parent_local]

    if has_base[u] == 0:
        translation = nodes[u].rest_offset
        if has_ik[u] != 0:
            rotation = ik_rot[u]
        else:
            rotation = _quat_identity()
    else:
        translation = _vec3_add(nodes[u].rest_offset, base_trans[u])
        if has_ik[u] != 0:
            rotation = _quat_mul(ik_rot[u], base_rot[u], err)
        else:
            rotation = base_rot[u]

    if src >= 0:
        if (flags & _FLAG_INHERIT_LOCAL) == 0:
            disp = _vec3_sub(local_trans[src], nodes[src].rest_offset)
            inh_rot_src = local_rot[src]
        else:
            inv_p = _quat_conj(parent_rot)
            disp = _quat_rotate(inv_p, _vec3_sub(model_trans[src], nodes[src].position))
            inh_rot_src = _quat_mul(_quat_mul(inv_p, model_rot[src], err), parent_rot, err)
        ratio = nodes[u].inherit_ratio
        if flags & _FLAG_INHERIT_TRANS:
            translation = _vec3_add(translation, _vec3_scale(disp, ratio))
        if flags & _FLAG_INHERIT_ROT:
            rotation = _quat_mul(rotation, _slerp_identity_c(inh_rot_src, ratio, err), err)

    if flags & _FLAG_FIXED_AXIS:
        rotation = _fixed_axis_unit_c(rotation, nodes[u].unit_fixed_axis)

    _compose_c(parent_trans, parent_rot, translation, rotation, &m_trans, &m_rot, err)
    local_trans[u] = translation
    local_rot[u] = rotation
    model_trans[u] = m_trans
    model_rot[u] = m_rot


cdef inline void _apply_local_c(
    int link_slot,
    QuatC current,
    QuatC desired,
    const _NativeBoneNode *nodes,
    const _NativeIkLink *links,
    const int *update_orders,
    const unsigned char *has_base,
    const Vec3C *base_trans,
    const QuatC *base_rot,
    unsigned char *has_ik,
    QuatC *ik_rot,
    Vec3C *local_trans,
    QuatC *local_rot,
    Vec3C *model_trans,
    QuatC *model_rot,
    int *err,
) noexcept nogil:
    cdef int u = links[link_slot].bone_local
    cdef QuatC inc = _quat_mul(desired, _quat_conj(current), err)
    cdef QuatC prev = ik_rot[u] if has_ik[u] != 0 else _quat_identity()
    cdef int offset = links[link_slot].update_offset
    cdef int count = links[link_slot].update_len
    cdef int i
    ik_rot[u] = _quat_mul(inc, prev, err)
    has_ik[u] = 1
    for i in range(offset, offset + count):
        _compute_bone_c(
            update_orders[i],
            nodes,
            has_base,
            base_trans,
            base_rot,
            has_ik,
            ik_rot,
            local_trans,
            local_rot,
            model_trans,
            model_rot,
            err,
        )


cdef inline void _step_c(
    Vec3C controller_pos,
    int target_local,
    int link_slot,
    double step,
    const _NativeBoneNode *nodes,
    const _NativeIkLink *links,
    const int *update_orders,
    const unsigned char *has_base,
    const Vec3C *base_trans,
    const QuatC *base_rot,
    unsigned char *has_ik,
    QuatC *ik_rot,
    Vec3C *local_trans,
    QuatC *local_rot,
    Vec3C *model_trans,
    QuatC *model_rot,
    Vec3C *angles,
    int *err,
) noexcept nogil:
    cdef int u
    cdef int parent_local
    cdef Vec3C pivot
    cdef QuatC current
    cdef QuatC parent_rot
    cdef QuatC inv_parent
    cdef Vec3C target_pos
    cdef Vec3C first
    cdef Vec3C second
    cdef double first_sq
    cdef double second_sq
    cdef int movable_count
    cdef int axis
    cdef Vec3C new_angle
    cdef QuatC rotation
    cdef double angle_size
    cdef double fraction
    cdef QuatC delta
    cdef QuatC desired
    cdef Vec3C bounded
    cdef double dot
    cdef int retry

    if step <= _C_EPS:
        return
    u = links[link_slot].bone_local
    pivot = model_trans[u]
    current = local_rot[u]
    parent_local = nodes[u].parent_local
    parent_rot = model_rot[parent_local] if parent_local >= 0 else _quat_identity()
    inv_parent = _quat_conj(parent_rot)
    target_pos = model_trans[target_local]
    first = _quat_rotate(inv_parent, _vec3_sub(target_pos, pivot))
    second = _quat_rotate(inv_parent, _vec3_sub(controller_pos, pivot))
    first_sq = first.x * first.x + first.y * first.y + first.z * first.z
    second_sq = second.x * second.x + second.y * second.y + second.z * second.z
    if first_sq <= _C_EPS_SQ or second_sq <= _C_EPS_SQ:
        return

    if links[link_slot].has_limits != 0:
        movable_count = links[link_slot].movable_count
        axis = links[link_slot].single_axis
        if movable_count == 0:
            return
        if movable_count == 1:
            new_angle = _hinge_c(
                first,
                second,
                angles[link_slot],
                axis,
                links[link_slot].limit_min,
                links[link_slot].limit_max,
                step,
            )
            angles[link_slot] = new_angle
            _apply_local_c(
                link_slot,
                current,
                _euler_xyz_c(new_angle),
                nodes,
                links,
                update_orders,
                has_base,
                base_trans,
                base_rot,
                has_ik,
                ik_rot,
                local_trans,
                local_rot,
                model_trans,
                model_rot,
                err,
            )
            return

    rotation = _between_c(first, second, err)
    if err[0] != 0:
        return
    angle_size = 2.0 * c_acos(c_fmin(c_fabs(rotation.w), 1.0))
    if angle_size <= _C_EPS:
        return
    fraction = c_fmin(1.0, step / angle_size)
    for retry in range(16):
        delta = _slerp_identity_c(rotation, fraction, err)
        desired = _quat_mul(delta, current, err)
        if err[0] != 0:
            return
        if links[link_slot].has_limits != 0:
            bounded = _limit_angles_c(
                desired,
                links[link_slot].limit_min,
                links[link_slot].limit_max,
                angles[link_slot],
            )
            desired = _euler_xyz_c(bounded)
            dot = c_fabs(
                current.x * desired.x
                + current.y * desired.y
                + current.z * desired.z
                + current.w * desired.w
            )
            if 2.0 * c_acos(c_fmin(dot, 1.0)) > step + 1e-9:
                fraction *= 0.5
                continue
            angles[link_slot] = bounded
        _apply_local_c(
            link_slot,
            current,
            desired,
            nodes,
            links,
            update_orders,
            has_base,
            base_trans,
            base_rot,
            has_ik,
            ik_rot,
            local_trans,
            local_rot,
            model_trans,
            model_rot,
            err,
        )
        break


cdef inline int _seed_fold_c(
    int target_local,
    int num_links,
    double step,
    const _NativeBoneNode *nodes,
    const _NativeIkLink *links,
    const int *update_orders,
    const unsigned char *has_base,
    const Vec3C *base_trans,
    const QuatC *base_rot,
    unsigned char *has_ik,
    QuatC *ik_rot,
    Vec3C *local_trans,
    QuatC *local_rot,
    Vec3C *model_trans,
    QuatC *model_rot,
    Vec3C *angles,
    int *err,
) noexcept nogil:
    cdef int j
    cdef int u
    cdef int parent_local
    cdef QuatC current
    cdef QuatC parent_rot
    cdef Vec3C direction
    cdef int order[3]
    cdef double keys[3]
    cdef int tmp
    cdef int ai
    cdef int axis_idx
    cdef Vec3C axis_vec
    cdef int si
    cdef double sign
    cdef double fold_angle
    cdef QuatC change
    cdef QuatC candidate
    cdef Vec3C bounded
    cdef double dot
    cdef double magnitude

    if step <= _C_EPS:
        return -1
    fold_angle = c_fmin(step, 0.2)
    for j in range(num_links - 1):
        u = links[j].bone_local
        current = local_rot[u]
        parent_local = nodes[u].parent_local
        parent_rot = model_rot[parent_local] if parent_local >= 0 else _quat_identity()
        direction = _quat_rotate(
            _quat_conj(parent_rot),
            _vec3_sub(model_trans[target_local], model_trans[u]),
        )
        order[0] = 0
        order[1] = 1
        order[2] = 2
        keys[0] = c_fabs(direction.x)
        keys[1] = c_fabs(direction.y)
        keys[2] = c_fabs(direction.z)
        if keys[order[0]] > keys[order[1]]:
            tmp = order[0]
            order[0] = order[1]
            order[1] = tmp
        if keys[order[1]] > keys[order[2]]:
            tmp = order[1]
            order[1] = order[2]
            order[2] = tmp
        if keys[order[0]] > keys[order[1]]:
            tmp = order[0]
            order[0] = order[1]
            order[1] = tmp

        for ai in range(3):
            axis_idx = order[ai]
            axis_vec = _vec3_make(
                1.0 if axis_idx == 0 else 0.0,
                1.0 if axis_idx == 1 else 0.0,
                1.0 if axis_idx == 2 else 0.0,
            )
            for si in range(2):
                sign = 1.0 if si == 0 else -1.0
                change = _axis_angle_c(axis_vec, sign * fold_angle)
                candidate = _quat_mul(change, current, err)
                if err[0] != 0:
                    return -1
                if links[j].has_limits != 0:
                    bounded = _limit_angles_c(
                        candidate,
                        links[j].limit_min,
                        links[j].limit_max,
                        angles[j],
                    )
                    candidate = _euler_xyz_c(bounded)
                dot = c_fabs(
                    current.x * candidate.x
                    + current.y * candidate.y
                    + current.z * candidate.z
                    + current.w * candidate.w
                )
                magnitude = 2.0 * c_acos(c_fmin(1.0, dot))
                if not (1e-8 < magnitude <= step + 1e-9):
                    continue
                _apply_local_c(
                    j,
                    current,
                    candidate,
                    nodes,
                    links,
                    update_orders,
                    has_base,
                    base_trans,
                    base_rot,
                    has_ik,
                    ik_rot,
                    local_trans,
                    local_rot,
                    model_trans,
                    model_rot,
                    err,
                )
                if links[j].has_limits != 0:
                    angles[j] = bounded
                return u
    return -1


cdef void _solve_chain_nogil(
    Vec3C controller_pos,
    int target_idx,
    int num_minimal,
    int num_links,
    int loop_count,
    double step,
    double tolerance,
    const _NativeBoneNode *nodes,
    const _NativeIkLink *links,
    const int *update_orders,
    const int *minimal_union,
    const unsigned char *has_base,
    const Vec3C *base_trans,
    const QuatC *base_rot,
    unsigned char *has_ik,
    QuatC *ik_rot,
    Vec3C *local_trans,
    QuatC *local_rot,
    Vec3C *model_trans,
    QuatC *model_rot,
    Vec3C *angles,
    QuatC *saved,
    int *out_iterations,
    double *out_initial,
    double *out_final,
    double *out_best,
    int *out_reason,
    int *err,
) noexcept nogil:
    """在纯 C nogil 环境中执行单条 IK 链的完整 CCD 求解循环。"""
    cdef double initial_residual = c_sqrt(_vec3_dist_sq(controller_pos, model_trans[target_idx]))
    cdef double final_residual = initial_residual
    cdef double best_sq = 0.0
    cdef double best = 0.0
    cdef double tolerance_sq = tolerance * tolerance
    cdef double previous
    cdef double residual_sq
    cdef bint dirty_since_save = False
    cdef bint tried_fold = False
    cdef int iterations = 0
    cdef int seed = -1
    cdef int reason = _REASON_ITERATION_LIMIT
    cdef int i, j, it, u
    cdef Vec3C zero_v = _vec3_make(0.0, 0.0, 0.0)
    cdef QuatC id_q = _quat_identity()
    cdef Vec3C bounded

    for j in range(num_links):
        if links[j].has_limits != 0:
            u = links[j].bone_local
            bounded = _limit_angles_c(
                local_rot[u], links[j].limit_min, links[j].limit_max, zero_v,
            )
            angles[j] = bounded
            _apply_local_c(
                j, local_rot[u], _euler_xyz_c(bounded),
                nodes, links, update_orders, has_base, base_trans, base_rot,
                has_ik, ik_rot, local_trans, local_rot, model_trans, model_rot, err,
            )
            if err[0] != 0:
                break

    if err[0] == 0:
        for j in range(num_links):
            u = links[j].bone_local
            saved[j] = ik_rot[u] if has_ik[u] != 0 else id_q
        best_sq = _vec3_dist_sq(controller_pos, model_trans[target_idx])
        best = c_sqrt(best_sq)
        for it in range(loop_count):
            if best <= tolerance:
                break
            iterations += 1
            previous = best
            for j in range(num_links):
                if links[j].bone_local == seed:
                    continue
                _step_c(
                    controller_pos, target_idx, j, step,
                    nodes, links, update_orders, has_base, base_trans, base_rot,
                    has_ik, ik_rot, local_trans, local_rot, model_trans, model_rot,
                    angles, err,
                )
                if err[0] != 0:
                    break
                dirty_since_save = True
                residual_sq = _vec3_dist_sq(controller_pos, model_trans[target_idx])
                if residual_sq < best_sq:
                    best_sq = residual_sq
                    best = c_sqrt(residual_sq)
                    for i in range(num_links):
                        u = links[i].bone_local
                        saved[i] = ik_rot[u] if has_ik[u] != 0 else id_q
                    dirty_since_save = False
                    if best_sq <= tolerance_sq:
                        break
            if err[0] != 0:
                break
            seed = -1
            if previous - best <= _C_EPS:
                if not tried_fold and iterations < loop_count and num_links > 1:
                    tried_fold = True
                    seed = _seed_fold_c(
                        target_idx, num_links, step,
                        nodes, links, update_orders, has_base, base_trans, base_rot,
                        has_ik, ik_rot, local_trans, local_rot, model_trans, model_rot,
                        angles, err,
                    )
                    if err[0] != 0:
                        break
                    if seed >= 0:
                        dirty_since_save = True
                        continue
                reason = _REASON_STALLED
                break
        if err[0] == 0:
            if dirty_since_save:
                for j in range(num_links):
                    u = links[j].bone_local
                    ik_rot[u] = saved[j]
                    has_ik[u] = 1
                for i in range(num_minimal):
                    _compute_bone_c(
                        minimal_union[i], nodes, has_base, base_trans, base_rot,
                        has_ik, ik_rot, local_trans, local_rot, model_trans, model_rot,
                        err,
                    )
                    if err[0] != 0:
                        break
            if err[0] == 0:
                if best <= tolerance:
                    reason = _REASON_CONVERGED
                final_residual = c_sqrt(
                    _vec3_dist_sq(controller_pos, model_trans[target_idx])
                )

    out_iterations[0] = iterations
    out_initial[0] = initial_residual
    out_final[0] = final_residual
    out_best[0] = best
    out_reason[0] = reason


cdef class _NativeIkChain:
    """保存单条 IK 链的只读 C 结构化拓扑与限位规划(直接使用全局 PMX 索引)。"""

    cdef _NativeIkLink *links
    cdef int *update_orders
    cdef int *active_nodes
    cdef int *minimal_union
    cdef int *full_deferred
    cdef int num_nodes
    cdef int num_minimal
    cdef int num_links
    cdef int num_full_deferred
    cdef int controller_pmx
    cdef int target_pmx
    cdef int loop_count
    cdef double angle_limit
    cdef bint has_external_parent
    cdef object full_deferred_obj

    def __cinit__(self):
        self.links = NULL
        self.update_orders = NULL
        self.active_nodes = NULL
        self.minimal_union = NULL
        self.full_deferred = NULL
        self.num_nodes = 0
        self.num_minimal = 0
        self.num_links = 0
        self.num_full_deferred = 0
        self.controller_pmx = -1
        self.target_pmx = -1
        self.loop_count = 0
        self.angle_limit = 0.0
        self.has_external_parent = False
        self.full_deferred_obj = None

    def __dealloc__(self):
        if self.links != NULL:
            free(self.links)
        if self.update_orders != NULL:
            free(self.update_orders)
        if self.active_nodes != NULL:
            free(self.active_nodes)
        if self.minimal_union != NULL:
            free(self.minimal_union)
        if self.full_deferred != NULL:
            free(self.full_deferred)


cdef class _NativeSkeletonPlan:
    """为只读 PmxSkeleton 编译全骨架静态 FK 节点与所有静态支持 IK 链的原生 C 规划。"""

    cdef _NativeBoneNode *all_nodes
    cdef int *all_order
    cdef int num_all_bones
    cdef int num_all_order
    cdef bint supports_full_fk
    cdef object all_order_obj
    cdef dict chains
    cdef int max_links

    def __cinit__(self):
        self.all_nodes = NULL
        self.all_order = NULL
        self.num_all_bones = 0
        self.num_all_order = 0
        self.supports_full_fk = False
        self.all_order_obj = None
        self.chains = {}
        self.max_links = 0

    def __dealloc__(self):
        if self.all_nodes != NULL:
            free(self.all_nodes)
        if self.all_order != NULL:
            free(self.all_order)

    def __init__(self, skeleton):
        bones = skeleton.bones
        unit_fixed = skeleton._unit_fixed_axis
        invalid_fixed = skeleton._invalid_fixed_axis
        ik_static = skeleton._ik_static_supported
        ik_minimal_orders = skeleton._ik_minimal_orders
        ik_minimal_union = skeleton._ik_minimal_union
        ik_deferred_orders = skeleton._ik_deferred_order
        eval_order = skeleton.topological_order

        cdef int n_bones = len(bones)
        cdef int n_order = len(eval_order)
        cdef int i, j, pmx_idx, flags
        cdef bint has_special = False

        self.num_all_bones = n_bones
        self.num_all_order = n_order
        self.all_order_obj = eval_order

        if n_bones > 0:
            self.all_nodes = <_NativeBoneNode *>calloc(n_bones, sizeof(_NativeBoneNode))
            if self.all_nodes == NULL:
                raise MemoryError("无法分配原生骨架节点内存")
        if n_order > 0:
            self.all_order = <int *>malloc(n_order * sizeof(int))
            if self.all_order == NULL:
                raise MemoryError("无法分配原生骨架求值顺序内存")
            for i in range(n_order):
                self.all_order[i] = <int>eval_order[i]

        for i in range(n_bones):
            b = bones[i]
            if (
                b.external_parent_index is not None
                or b.deform_after_physics
                or i in invalid_fixed
            ):
                has_special = True
            self.all_nodes[i].pmx_index = i
            self.all_nodes[i].parent_local = b.parent_index
            inh_idx = b.inherit_parent_index
            self.all_nodes[i].inherit_local_idx = (
                inh_idx if (inh_idx is not None and inh_idx >= 0) else -1
            )
            flags = 0
            if b.inherit_rot:
                flags |= _FLAG_INHERIT_ROT
            if b.inherit_trans:
                flags |= _FLAG_INHERIT_TRANS
            if b.inherit_local:
                flags |= _FLAG_INHERIT_LOCAL
            if b.fixed_axis is not None:
                uf = unit_fixed.get(i)
                if uf is not None:
                    flags |= _FLAG_FIXED_AXIS
                    self.all_nodes[i].unit_fixed_axis = _vec3_make(uf[0], uf[1], uf[2])
            self.all_nodes[i].flags = flags
            self.all_nodes[i].inherit_ratio = (
                b.inherit_ratio if b.inherit_ratio is not None else 0.0
            )
            ro = b.rest_offset
            self.all_nodes[i].rest_offset = _vec3_make(ro[0], ro[1], ro[2])
            pos = b.position
            self.all_nodes[i].position = _vec3_make(pos[0], pos[1], pos[2])

        self.supports_full_fk = (n_bones > 0) and (not has_special)

        for controller in skeleton.ik_order:
            if not ik_static.get(controller, False):
                continue
            chain_bone = bones[controller]
            target = chain_bone.ik_target_index
            if target is None:
                continue
            minimal_union = ik_minimal_union[controller]
            minimal_orders = ik_minimal_orders[controller]
            links_py = chain_bone.ik_links

            active_list = list(minimal_union)
            active_set = set(active_list)
            has_ext = False
            for pmx_idx in minimal_union:
                b = bones[pmx_idx]
                if b.external_parent_index is not None:
                    has_ext = True
                if b.fixed_axis is not None and pmx_idx not in unit_fixed:
                    has_ext = True
                p_idx = b.parent_index
                if p_idx >= 0 and p_idx not in active_set:
                    active_set.add(p_idx)
                    active_list.append(p_idx)
                inh_idx = b.inherit_parent_index
                if inh_idx is not None and inh_idx >= 0 and inh_idx not in active_set:
                    active_set.add(inh_idx)
                    active_list.append(inh_idx)

            plan = _NativeIkChain()
            plan.controller_pmx = controller
            plan.target_pmx = target
            plan.loop_count = chain_bone.ik_loop_count or 0
            plan.angle_limit = chain_bone.ik_angle_limit or 0.0
            plan.has_external_parent = has_ext
            plan.num_minimal = len(minimal_union)
            plan.num_nodes = len(active_list)
            plan.num_links = len(links_py)

            plan.links = <_NativeIkLink *>calloc(plan.num_links, sizeof(_NativeIkLink))
            plan.active_nodes = <int *>malloc(plan.num_nodes * sizeof(int))
            plan.minimal_union = <int *>malloc(plan.num_minimal * sizeof(int))
            if (
                plan.links == NULL
                or plan.active_nodes == NULL
                or plan.minimal_union == NULL
            ):
                raise MemoryError("无法分配原生 IK 链内存")

            for i in range(plan.num_nodes):
                plan.active_nodes[i] = <int>active_list[i]
            for i in range(plan.num_minimal):
                plan.minimal_union[i] = <int>minimal_union[i]

            deferred_py = ik_deferred_orders.get(controller, ())
            plan.full_deferred_obj = deferred_py
            plan.num_full_deferred = len(deferred_py)
            if plan.num_full_deferred > 0:
                plan.full_deferred = <int *>malloc(plan.num_full_deferred * sizeof(int))
                if plan.full_deferred == NULL:
                    raise MemoryError("无法分配原生 IK 下游刷新序列内存")
                for i in range(plan.num_full_deferred):
                    plan.full_deferred[i] = <int>deferred_py[i]

            flat_updates = []
            for j, link in enumerate(links_py):
                plan.links[j].bone_local = link.bone_index
                if link.limit_min is not None and link.limit_max is not None:
                    plan.links[j].has_limits = 1
                    lmin = link.limit_min
                    lmax = link.limit_max
                    plan.links[j].limit_min = _vec3_make(lmin[0], lmin[1], lmin[2])
                    plan.links[j].limit_max = _vec3_make(lmax[0], lmax[1], lmax[2])
                    m0 = 1 if lmax[0] - lmin[0] > _C_EPS else 0
                    m1 = 1 if lmax[1] - lmin[1] > _C_EPS else 0
                    m2 = 1 if lmax[2] - lmin[2] > _C_EPS else 0
                    plan.links[j].movable_count = m0 + m1 + m2
                    plan.links[j].single_axis = 0 if m0 else (1 if m1 else (2 if m2 else -1))
                else:
                    plan.links[j].has_limits = 0
                    plan.links[j].movable_count = 0
                    plan.links[j].single_axis = -1
                order_for_link = minimal_orders[link.bone_index]
                plan.links[j].update_offset = len(flat_updates)
                plan.links[j].update_len = len(order_for_link)
                for pmx_idx in order_for_link:
                    flat_updates.append(pmx_idx)

            if flat_updates:
                plan.update_orders = <int *>malloc(len(flat_updates) * sizeof(int))
                if plan.update_orders == NULL:
                    raise MemoryError("无法分配原生 IK 更新序列内存")
                for i, pmx_idx in enumerate(flat_updates):
                    plan.update_orders[i] = pmx_idx

            self.chains[controller] = plan
            if plan.num_links > self.max_links:
                self.max_links = plan.num_links


cdef extern from "structmember.h":
    ctypedef struct PyMemberDef:
        const char *name
        int type
        Py_ssize_t offset
        int flags
        const char *doc

cdef extern from "descrobject.h":
    ctypedef struct PyMemberDescrObject:
        PyMemberDef *d_member

cdef extern from "Python.h":
    object PyType_GenericAlloc(PyTypeObject *t, Py_ssize_t nitems)

cdef inline Py_ssize_t _slot_offset(type cls, str name) except -1:
    cdef object descr = getattr(cls, name)
    return (<PyMemberDescrObject *><PyObject *>descr).d_member.offset

cdef inline void _slot_set(object inst, Py_ssize_t offset, object value) noexcept:
    cdef PyObject **slot_ptr = <PyObject **>(<char *><PyObject *>inst + offset)
    cdef PyObject *old = slot_ptr[0]
    Py_INCREF(value)
    slot_ptr[0] = <PyObject *>value
    Py_XDECREF(old)

cdef inline tuple _vec3_to_tuple(Vec3C v):
    cdef tuple t = PyTuple_New(3)
    cdef object x = PyFloat_FromDouble(v.x)
    cdef object y = PyFloat_FromDouble(v.y)
    cdef object z = PyFloat_FromDouble(v.z)
    Py_INCREF(x)
    Py_INCREF(y)
    Py_INCREF(z)
    PyTuple_SET_ITEM(t, 0, x)
    PyTuple_SET_ITEM(t, 1, y)
    PyTuple_SET_ITEM(t, 2, z)
    return t

cdef inline tuple _quat_to_tuple(QuatC q):
    cdef tuple t = PyTuple_New(4)
    cdef object x = PyFloat_FromDouble(q.x)
    cdef object y = PyFloat_FromDouble(q.y)
    cdef object z = PyFloat_FromDouble(q.z)
    cdef object w = PyFloat_FromDouble(q.w)
    Py_INCREF(x)
    Py_INCREF(y)
    Py_INCREF(z)
    Py_INCREF(w)
    PyTuple_SET_ITEM(t, 0, x)
    PyTuple_SET_ITEM(t, 1, y)
    PyTuple_SET_ITEM(t, 2, z)
    PyTuple_SET_ITEM(t, 3, w)
    return t


cdef class _NativeIkWorkspace:
    """挂在 PmxPoseEvaluator 上的可复用原生 C 工作缓冲,支持全骨架 FK 与零回调 CCD 求解。"""

    cdef _NativeSkeletonPlan _plan
    cdef int _cap_bones
    cdef int _cap_links
    cdef Vec3C *_local_trans
    cdef QuatC *_local_rot
    cdef Vec3C *_model_trans
    cdef QuatC *_model_rot
    cdef Vec3C *_base_trans
    cdef QuatC *_base_rot
    cdef unsigned char *_has_base
    cdef QuatC *_ik_rot
    cdef unsigned char *_has_ik
    cdef int *_order_buf
    cdef Vec3C *_angles
    cdef QuatC *_saved
    cdef QuatC *_backup_ik
    cdef unsigned char *_backup_has_ik

    @property
    def supports_full_fk(self) -> bint:
        return self._plan.supports_full_fk

    def __cinit__(self, _NativeSkeletonPlan plan):
        self._plan = plan
        self._cap_bones = plan.num_all_bones if plan.num_all_bones > 0 else 1
        self._cap_links = plan.max_links if plan.max_links > 0 else 1
        self._local_trans = <Vec3C *>malloc(self._cap_bones * sizeof(Vec3C))
        self._local_rot = <QuatC *>malloc(self._cap_bones * sizeof(QuatC))
        self._model_trans = <Vec3C *>malloc(self._cap_bones * sizeof(Vec3C))
        self._model_rot = <QuatC *>malloc(self._cap_bones * sizeof(QuatC))
        self._base_trans = <Vec3C *>malloc(self._cap_bones * sizeof(Vec3C))
        self._base_rot = <QuatC *>malloc(self._cap_bones * sizeof(QuatC))
        self._has_base = <unsigned char *>malloc(self._cap_bones * sizeof(unsigned char))
        self._ik_rot = <QuatC *>malloc(self._cap_bones * sizeof(QuatC))
        self._has_ik = <unsigned char *>malloc(self._cap_bones * sizeof(unsigned char))
        self._order_buf = <int *>malloc(self._cap_bones * sizeof(int))
        self._angles = <Vec3C *>malloc(self._cap_links * sizeof(Vec3C))
        self._saved = <QuatC *>malloc(self._cap_links * sizeof(QuatC))
        self._backup_ik = <QuatC *>malloc(self._cap_links * sizeof(QuatC))
        self._backup_has_ik = <unsigned char *>malloc(self._cap_links * sizeof(unsigned char))
        if (
            self._local_trans == NULL
            or self._local_rot == NULL
            or self._model_trans == NULL
            or self._model_rot == NULL
            or self._base_trans == NULL
            or self._base_rot == NULL
            or self._has_base == NULL
            or self._ik_rot == NULL
            or self._has_ik == NULL
            or self._order_buf == NULL
            or self._angles == NULL
            or self._saved == NULL
            or self._backup_ik == NULL
            or self._backup_has_ik == NULL
        ):
            raise MemoryError("无法分配原生 IK 工作缓冲")

    def __dealloc__(self):
        if self._local_trans != NULL:
            free(self._local_trans)
        if self._local_rot != NULL:
            free(self._local_rot)
        if self._model_trans != NULL:
            free(self._model_trans)
        if self._model_rot != NULL:
            free(self._model_rot)
        if self._base_trans != NULL:
            free(self._base_trans)
        if self._base_rot != NULL:
            free(self._base_rot)
        if self._has_base != NULL:
            free(self._has_base)
        if self._ik_rot != NULL:
            free(self._ik_rot)
        if self._has_ik != NULL:
            free(self._has_ik)
        if self._order_buf != NULL:
            free(self._order_buf)
        if self._angles != NULL:
            free(self._angles)
        if self._saved != NULL:
            free(self._saved)
        if self._backup_ik != NULL:
            free(self._backup_ik)
        if self._backup_has_ik != NULL:
            free(self._backup_has_ik)

    def begin_frame_fk(self, tuple order_tuple, dict base_map):
        """在纯 C 缓冲区中一次性完成整帧初始 FK 求值(结果常驻 C 缓冲)。"""
        cdef _NativeSkeletonPlan plan = self._plan
        cdef int n_bones = plan.num_all_bones
        cdef int n_order
        cdef int *order_ptr
        cdef int i, pmx_idx
        cdef int err = 0
        cdef tuple t_obj
        cdef tuple r_obj
        cdef const _NativeBoneNode *nodes = plan.all_nodes

        memset(self._has_base, 0, n_bones * sizeof(unsigned char))
        memset(self._has_ik, 0, n_bones * sizeof(unsigned char))

        if base_map:
            for pmx_idx_obj, base_obj in base_map.items():
                pmx_idx = <int>pmx_idx_obj
                self._has_base[pmx_idx] = 1
                t_obj = base_obj.translation
                r_obj = base_obj.rotation
                self._base_trans[pmx_idx] = _vec3_make(t_obj[0], t_obj[1], t_obj[2])
                self._base_rot[pmx_idx] = _quat_make(r_obj[0], r_obj[1], r_obj[2], r_obj[3])

        if order_tuple is plan.all_order_obj:
            order_ptr = plan.all_order
            n_order = plan.num_all_order
        else:
            n_order = <int>len(order_tuple)
            order_ptr = self._order_buf
            for i in range(n_order):
                order_ptr[i] = <int>order_tuple[i]

        with nogil:
            for i in range(n_order):
                _compute_bone_c(
                    order_ptr[i],
                    nodes,
                    self._has_base,
                    self._base_trans,
                    self._base_rot,
                    self._has_ik,
                    self._ik_rot,
                    self._local_trans,
                    self._local_rot,
                    self._model_trans,
                    self._model_rot,
                    &err,
                )
                if err != 0:
                    break

        if err != 0:
            raise ValueError("原生 FK 数值归一化遇到零长度向量或四元数")

    def solve_chain_in_place(
        self,
        int controller_index,
        tuple affected,
        str source,
        double tolerance,
        tuple deferred_order,
    ):
        """在常驻 C 缓冲区中直接完成单条 IK 链 CCD 求解及其下游 deferred 骨骼刷新。"""
        cdef _NativeSkeletonPlan plan = self._plan
        cdef _NativeIkChain chain = plan.chains.get(controller_index)
        cdef int num_links
        cdef int i, j, u
        cdef int n_def
        cdef int *def_ptr
        cdef int iterations = 0
        cdef double initial_residual = 0.0
        cdef double final_residual = 0.0
        cdef double best = 0.0
        cdef int reason = _REASON_ITERATION_LIMIT
        cdef int err = 0
        cdef const _NativeBoneNode *nodes = plan.all_nodes
        cdef Vec3C controller_pos

        if chain is None or chain.has_external_parent:
            return None

        num_links = chain.num_links
        controller_pos = self._model_trans[controller_index]

        for j in range(num_links):
            u = chain.links[j].bone_local
            self._backup_has_ik[j] = self._has_ik[u]
            self._backup_ik[j] = self._ik_rot[u]

        if deferred_order is chain.full_deferred_obj:
            def_ptr = chain.full_deferred
            n_def = chain.num_full_deferred
        else:
            n_def = <int>len(deferred_order)
            def_ptr = self._order_buf
            for i in range(n_def):
                def_ptr[i] = <int>deferred_order[i]

        with nogil:
            _solve_chain_nogil(
                controller_pos,
                chain.target_pmx,
                chain.num_minimal,
                num_links,
                chain.loop_count,
                chain.angle_limit,
                tolerance,
                nodes,
                chain.links,
                chain.update_orders,
                chain.minimal_union,
                self._has_base,
                self._base_trans,
                self._base_rot,
                self._has_ik,
                self._ik_rot,
                self._local_trans,
                self._local_rot,
                self._model_trans,
                self._model_rot,
                self._angles,
                self._saved,
                &iterations,
                &initial_residual,
                &final_residual,
                &best,
                &reason,
                &err,
            )
            if err == 0 and n_def > 0:
                for i in range(n_def):
                    _compute_bone_c(
                        def_ptr[i],
                        nodes,
                        self._has_base,
                        self._base_trans,
                        self._base_rot,
                        self._has_ik,
                        self._ik_rot,
                        self._local_trans,
                        self._local_rot,
                        self._model_trans,
                        self._model_rot,
                        &err,
                    )
                    if err != 0:
                        break

        if err != 0:
            for j in range(num_links):
                u = chain.links[j].bone_local
                self._has_ik[u] = self._backup_has_ik[j]
                self._ik_rot[u] = self._backup_ik[j]
            raise ValueError("原生 IK 数值归一化遇到零长度向量或四元数")

        if reason == _REASON_CONVERGED:
            reason_str = "converged"
        elif reason == _REASON_STALLED:
            reason_str = "stalled"
        else:
            reason_str = "iteration_limit"

        return PmxIkResult(
            controller_index,
            chain.target_pmx,
            True,
            source,
            iterations,
            initial_residual,
            final_residual,
            best,
            reason_str,
            affected,
        )

    def export_to_lists(
        self,
        tuple order_tuple,
        list local_trans_list,
        list local_rot_list,
        list model_trans_list,
        list model_rot_list,
        dict local_ik_map,
    ):
        """异常回退时将常驻 C 缓冲区同步回 Python 扁平列表与 local_ik。"""
        cdef int i, pmx_idx
        cdef int n_order = <int>len(order_tuple)
        cdef Vec3C lt, mt
        cdef QuatC lr, mr, ikr
        for i in range(n_order):
            pmx_idx = <int>order_tuple[i]
            lt = self._local_trans[pmx_idx]
            lr = self._local_rot[pmx_idx]
            mt = self._model_trans[pmx_idx]
            mr = self._model_rot[pmx_idx]
            local_trans_list[pmx_idx] = (lt.x, lt.y, lt.z)
            local_rot_list[pmx_idx] = (lr.x, lr.y, lr.z, lr.w)
            model_trans_list[pmx_idx] = (mt.x, mt.y, mt.z)
            model_rot_list[pmx_idx] = (mr.x, mr.y, mr.z, mr.w)
            if self._has_ik[pmx_idx] != 0:
                ikr = self._ik_rot[pmx_idx]
                local_ik_map[pmx_idx] = (ikr.x, ikr.y, ikr.z, ikr.w)

    def materialize_bones(
        self,
        tuple requested,
        tuple bones,
        object bone_deltas,
        object identity_tf,
        object scene_root,
        object tf_cls,
        object pose_cls,
    ):
        """仅对 requested 骨骼从常驻 C 缓冲一次性物化 PmxBonePose 字典。"""
        cdef dict result = {}
        cdef int i, idx
        cdef int n_req = <int>len(requested)
        cdef Vec3C lt, mt, s_trans, st
        cdef QuatC lr, mr, s_rot, sr
        cdef bint has_scene = scene_root is not None
        cdef bint has_deltas = bool(bone_deltas)
        cdef int err = 0
        cdef tuple t_obj, r_obj
        cdef object idx_obj, bone, delta, local_tf, model_tf, scene_tf, pose_obj
        cdef tuple empty_diag = ()
        cdef str status_available = "available"
        cdef PyTypeObject *tf_type = <PyTypeObject *><PyObject *>tf_cls
        cdef PyTypeObject *pose_type = <PyTypeObject *><PyObject *>pose_cls
        cdef Py_ssize_t off_tf_trans = _slot_offset(tf_cls, "translation")
        cdef Py_ssize_t off_tf_rot = _slot_offset(tf_cls, "rotation")
        cdef Py_ssize_t off_p_idx = _slot_offset(pose_cls, "index")
        cdef Py_ssize_t off_p_rest = _slot_offset(pose_cls, "rest_offset")
        cdef Py_ssize_t off_p_delta = _slot_offset(pose_cls, "animation_delta")
        cdef Py_ssize_t off_p_local = _slot_offset(pose_cls, "local_transform")
        cdef Py_ssize_t off_p_model = _slot_offset(pose_cls, "model_transform")
        cdef Py_ssize_t off_p_scene = _slot_offset(pose_cls, "scene_transform")
        cdef Py_ssize_t off_p_status = _slot_offset(pose_cls, "status")
        cdef Py_ssize_t off_p_diag = _slot_offset(pose_cls, "diagnostics")

        if has_scene:
            t_obj = scene_root.translation
            r_obj = scene_root.rotation
            s_trans = _vec3_make(t_obj[0], t_obj[1], t_obj[2])
            s_rot = _quat_make(r_obj[0], r_obj[1], r_obj[2], r_obj[3])

        for i in range(n_req):
            idx_obj = requested[i]
            idx = <int>idx_obj
            bone = bones[idx]
            delta = bone_deltas.get(idx_obj, identity_tf) if has_deltas else identity_tf
            lt = self._local_trans[idx]
            lr = self._local_rot[idx]
            mt = self._model_trans[idx]
            mr = self._model_rot[idx]

            local_tf = PyType_GenericAlloc(tf_type, 0)
            _slot_set(local_tf, off_tf_trans, _vec3_to_tuple(lt))
            _slot_set(local_tf, off_tf_rot, _quat_to_tuple(lr))

            model_tf = PyType_GenericAlloc(tf_type, 0)
            _slot_set(model_tf, off_tf_trans, _vec3_to_tuple(mt))
            _slot_set(model_tf, off_tf_rot, _quat_to_tuple(mr))

            if has_scene:
                _compose_c(s_trans, s_rot, mt, mr, &st, &sr, &err)
                scene_tf = PyType_GenericAlloc(tf_type, 0)
                _slot_set(scene_tf, off_tf_trans, _vec3_to_tuple(st))
                _slot_set(scene_tf, off_tf_rot, _quat_to_tuple(sr))
            else:
                scene_tf = None

            pose_obj = PyType_GenericAlloc(pose_type, 0)
            _slot_set(pose_obj, off_p_idx, idx_obj)
            _slot_set(pose_obj, off_p_rest, bone.rest_offset)
            _slot_set(pose_obj, off_p_delta, delta)
            _slot_set(pose_obj, off_p_local, local_tf)
            _slot_set(pose_obj, off_p_model, model_tf)
            _slot_set(pose_obj, off_p_scene, scene_tf)
            _slot_set(pose_obj, off_p_status, status_available)
            _slot_set(pose_obj, off_p_diag, empty_diag)
            result[idx_obj] = pose_obj
        return result

    def solve_chain(
        self,
        int controller_index,
        tuple affected,
        str source,
        double tolerance,
        list local_trans_list,
        list local_rot_list,
        list model_trans_list,
        list model_rot_list,
        dict base_map,
        dict local_ik_map,
    ):
        """在纯 C nogil 内核中完成单条 IK 链的完整 CCD 求解并写回扁平缓存。"""
        cdef _NativeSkeletonPlan plan = self._plan
        cdef _NativeIkChain chain = plan.chains.get(controller_index)
        cdef int num_nodes
        cdef int num_minimal
        cdef int num_links
        cdef int i, j, u, pmx_idx
        cdef tuple t_obj
        cdef tuple r_obj
        cdef object base_obj
        cdef object ik_obj
        cdef Vec3C controller_pos
        cdef int iterations = 0
        cdef double initial_residual = 0.0
        cdef double final_residual = 0.0
        cdef double best = 0.0
        cdef int reason = _REASON_ITERATION_LIMIT
        cdef int err = 0
        cdef Vec3C zero_v = _vec3_make(0.0, 0.0, 0.0)
        cdef QuatC id_q = _quat_identity()
        cdef const _NativeBoneNode *nodes = plan.all_nodes
        cdef int *active_nodes
        cdef int *minimal_union

        if chain is None or chain.has_external_parent:
            return None

        num_nodes = chain.num_nodes
        num_minimal = chain.num_minimal
        num_links = chain.num_links
        active_nodes = chain.active_nodes
        minimal_union = chain.minimal_union

        t_obj = model_trans_list[controller_index]
        controller_pos = _vec3_make(t_obj[0], t_obj[1], t_obj[2])

        for i in range(num_nodes):
            pmx_idx = active_nodes[i]
            t_obj = local_trans_list[pmx_idx]
            r_obj = local_rot_list[pmx_idx]
            self._local_trans[pmx_idx] = _vec3_make(t_obj[0], t_obj[1], t_obj[2])
            self._local_rot[pmx_idx] = _quat_make(r_obj[0], r_obj[1], r_obj[2], r_obj[3])
            t_obj = model_trans_list[pmx_idx]
            r_obj = model_rot_list[pmx_idx]
            self._model_trans[pmx_idx] = _vec3_make(t_obj[0], t_obj[1], t_obj[2])
            self._model_rot[pmx_idx] = _quat_make(r_obj[0], r_obj[1], r_obj[2], r_obj[3])
            if i < num_minimal:
                base_obj = base_map.get(pmx_idx)
                if base_obj is None:
                    self._has_base[pmx_idx] = 0
                    self._base_trans[pmx_idx] = zero_v
                    self._base_rot[pmx_idx] = id_q
                else:
                    self._has_base[pmx_idx] = 1
                    t_obj = base_obj.translation
                    r_obj = base_obj.rotation
                    self._base_trans[pmx_idx] = _vec3_make(t_obj[0], t_obj[1], t_obj[2])
                    self._base_rot[pmx_idx] = _quat_make(r_obj[0], r_obj[1], r_obj[2], r_obj[3])
                ik_obj = local_ik_map.get(pmx_idx)
                if ik_obj is None:
                    self._has_ik[pmx_idx] = 0
                    self._ik_rot[pmx_idx] = id_q
                else:
                    self._has_ik[pmx_idx] = 1
                    r_obj = <tuple>ik_obj
                    self._ik_rot[pmx_idx] = _quat_make(r_obj[0], r_obj[1], r_obj[2], r_obj[3])

        with nogil:
            _solve_chain_nogil(
                controller_pos,
                chain.target_pmx,
                num_minimal,
                num_links,
                chain.loop_count,
                chain.angle_limit,
                tolerance,
                nodes,
                chain.links,
                chain.update_orders,
                minimal_union,
                self._has_base,
                self._base_trans,
                self._base_rot,
                self._has_ik,
                self._ik_rot,
                self._local_trans,
                self._local_rot,
                self._model_trans,
                self._model_rot,
                self._angles,
                self._saved,
                &iterations,
                &initial_residual,
                &final_residual,
                &best,
                &reason,
                &err,
            )

        if err != 0:
            raise ValueError("原生 IK 数值归一化遇到零长度向量或四元数")

        for j in range(num_links):
            u = chain.links[j].bone_local
            if self._has_ik[u] != 0:
                local_ik_map[u] = (
                    self._ik_rot[u].x,
                    self._ik_rot[u].y,
                    self._ik_rot[u].z,
                    self._ik_rot[u].w,
                )
        for i in range(num_minimal):
            pmx_idx = minimal_union[i]
            local_trans_list[pmx_idx] = (
                self._local_trans[pmx_idx].x,
                self._local_trans[pmx_idx].y,
                self._local_trans[pmx_idx].z,
            )
            local_rot_list[pmx_idx] = (
                self._local_rot[pmx_idx].x,
                self._local_rot[pmx_idx].y,
                self._local_rot[pmx_idx].z,
                self._local_rot[pmx_idx].w,
            )
            model_trans_list[pmx_idx] = (
                self._model_trans[pmx_idx].x,
                self._model_trans[pmx_idx].y,
                self._model_trans[pmx_idx].z,
            )
            model_rot_list[pmx_idx] = (
                self._model_rot[pmx_idx].x,
                self._model_rot[pmx_idx].y,
                self._model_rot[pmx_idx].z,
                self._model_rot[pmx_idx].w,
            )

        if reason == _REASON_CONVERGED:
            reason_str = "converged"
        elif reason == _REASON_STALLED:
            reason_str = "stalled"
        else:
            reason_str = "iteration_limit"

        return PmxIkResult(
            controller_index,
            chain.target_pmx,
            True,
            source,
            iterations,
            initial_residual,
            final_residual,
            best,
            reason_str,
            affected,
        )


cdef inline tuple _unit_quaternion(tuple rotation):
    cdef int err = 0
    cdef QuatC q = _quat_unit(
        _quat_make(rotation[0], rotation[1], rotation[2], rotation[3]), &err
    )
    if err != 0:
        raise ValueError("四元数长度为零")
    return q.x, q.y, q.z, q.w


cdef inline tuple _multiply_unit(tuple left, tuple right):
    cdef int err = 0
    cdef QuatC q = _quat_mul(
        _quat_make(left[0], left[1], left[2], left[3]),
        _quat_make(right[0], right[1], right[2], right[3]),
        &err,
    )
    if err != 0:
        raise ValueError("四元数长度为零")
    return q.x, q.y, q.z, q.w


cdef inline tuple _rotate_vector(tuple rotation, tuple vector):
    cdef Vec3C v = _quat_rotate(
        _quat_make(rotation[0], rotation[1], rotation[2], rotation[3]),
        _vec3_make(vector[0], vector[1], vector[2]),
    )
    return v.x, v.y, v.z


cdef inline tuple _between_vectors(tuple first, tuple second):
    cdef int err = 0
    cdef QuatC q = _between_c(
        _vec3_make(first[0], first[1], first[2]),
        _vec3_make(second[0], second[1], second[2]),
        &err,
    )
    if err != 0:
        raise ValueError("方向向量长度为零")
    return q.x, q.y, q.z, q.w


cdef inline tuple _slerp_identity(tuple rotation, double weight):
    cdef int err = 0
    cdef QuatC q = _slerp_identity_c(
        _quat_make(rotation[0], rotation[1], rotation[2], rotation[3]),
        weight,
        &err,
    )
    if err != 0:
        raise ValueError("四元数长度为零")
    return q.x, q.y, q.z, q.w


class _FastPmxIkSolver(PmxIkSolver):
    """在 Python 姿态回调之外编译 CCD 的向量与四元数内核(保留 5 参数兼容接口)。"""

    def _distance_sq_to(self, tuple origin, int target):
        cdef tuple pos = self._position(target)
        cdef double dx = origin[0] - pos[0]
        cdef double dy = origin[1] - pos[1]
        cdef double dz = origin[2] - pos[2]
        return dx * dx + dy * dy + dz * dz

    def _distance_to(self, tuple origin, int target):
        cdef tuple pos = self._position(target)
        cdef double dx = origin[0] - pos[0]
        cdef double dy = origin[1] - pos[1]
        cdef double dz = origin[2] - pos[2]
        return c_sqrt(dx * dx + dy * dy + dz * dz)

    def _apply_local(self, int index, tuple current, tuple desired):
        cdef tuple inverse = (-current[0], -current[1], -current[2], current[3])
        cdef tuple increment = _multiply_unit(desired, inverse)
        cdef tuple previous = self._rotations.get(index, _IDENTITY)
        self._rotations[index] = _multiply_unit(increment, previous)
        self._update(index)

    def _step(
        self,
        int controller,
        int target,
        link,
        double step,
        dict angles,
        controller_pos=None,
        movable_info=None,
    ):
        cdef int index
        cdef tuple pivot
        cdef tuple parent_rotation
        cdef tuple target_position
        cdef tuple controller_position
        cdef tuple current
        cdef object low
        cdef object high
        cdef Vec3C first_c
        cdef Vec3C second_c
        cdef Vec3C ang_c
        cdef Vec3C low_c
        cdef Vec3C high_c
        cdef Vec3C bounded_c
        cdef QuatC inv_parent
        cdef QuatC cur_c
        cdef QuatC rot_c
        cdef QuatC delta_c
        cdef QuatC desired_c
        cdef double angle_size
        cdef double fraction
        cdef double dot
        cdef double first_sq
        cdef double second_sq
        cdef int movable_count
        cdef int axis
        cdef int err = 0
        cdef int retry

        if step <= _C_EPS:
            return
        index = link.bone_index
        pivot = self._position(index)
        current = self._local_rotation(index)
        parent_rotation = self._parent_rotation(index)
        target_position = self._position(target)
        controller_position = (
            self._position(controller) if controller_pos is None else controller_pos
        )
        inv_parent = _quat_make(
            -parent_rotation[0],
            -parent_rotation[1],
            -parent_rotation[2],
            parent_rotation[3],
        )
        first_c = _quat_rotate(
            inv_parent,
            _vec3_make(
                target_position[0] - pivot[0],
                target_position[1] - pivot[1],
                target_position[2] - pivot[2],
            ),
        )
        second_c = _quat_rotate(
            inv_parent,
            _vec3_make(
                controller_position[0] - pivot[0],
                controller_position[1] - pivot[1],
                controller_position[2] - pivot[2],
            ),
        )
        first_sq = first_c.x * first_c.x + first_c.y * first_c.y + first_c.z * first_c.z
        second_sq = (
            second_c.x * second_c.x + second_c.y * second_c.y + second_c.z * second_c.z
        )
        if first_sq <= _C_EPS_SQ or second_sq <= _C_EPS_SQ:
            return
        low = link.limit_min
        high = link.limit_max
        if low is not None and high is not None:
            low_c = _vec3_make(low[0], low[1], low[2])
            high_c = _vec3_make(high[0], high[1], high[2])
            if movable_info is None:
                m0 = 1 if high_c.x - low_c.x > _C_EPS else 0
                m1 = 1 if high_c.y - low_c.y > _C_EPS else 0
                m2 = 1 if high_c.z - low_c.z > _C_EPS else 0
                movable_count = m0 + m1 + m2
                axis = 0 if m0 else (1 if m1 else 2)
            else:
                movable_count = movable_info[0]
                axis = movable_info[1]
            if movable_count == 0:
                return
            if movable_count == 1:
                t_ang = angles[index]
                ang_c = _hinge_c(
                    first_c,
                    second_c,
                    _vec3_make(t_ang[0], t_ang[1], t_ang[2]),
                    axis,
                    low_c,
                    high_c,
                    step,
                )
                angles[index] = (ang_c.x, ang_c.y, ang_c.z)
                desired_c = _euler_xyz_c(ang_c)
                self._apply_local(
                    index,
                    current,
                    (desired_c.x, desired_c.y, desired_c.z, desired_c.w),
                )
                return
        rot_c = _between_c(first_c, second_c, &err)
        if err != 0:
            raise ValueError("方向向量长度为零")
        angle_size = 2.0 * c_acos(c_fmin(c_fabs(rot_c.w), 1.0))
        if angle_size <= _C_EPS:
            return
        cur_c = _quat_make(current[0], current[1], current[2], current[3])
        fraction = c_fmin(1.0, step / angle_size)
        for retry in range(16):
            delta_c = _slerp_identity_c(rot_c, fraction, &err)
            desired_c = _quat_mul(delta_c, cur_c, &err)
            if err != 0:
                raise ValueError("四元数长度为零")
            if low is not None and high is not None:
                t_ang = angles[index]
                bounded_c = _limit_angles_c(
                    desired_c,
                    low_c,
                    high_c,
                    _vec3_make(t_ang[0], t_ang[1], t_ang[2]),
                )
                desired_c = _euler_xyz_c(bounded_c)
                dot = c_fabs(
                    cur_c.x * desired_c.x
                    + cur_c.y * desired_c.y
                    + cur_c.z * desired_c.z
                    + cur_c.w * desired_c.w
                )
                if 2.0 * c_acos(c_fmin(dot, 1.0)) > step + 1e-9:
                    fraction *= 0.5
                    continue
                angles[index] = (bounded_c.x, bounded_c.y, bounded_c.z)
            self._apply_local(
                index,
                current,
                (desired_c.x, desired_c.y, desired_c.z, desired_c.w),
            )
            break


PmxIkSolver = _FastPmxIkSolver
