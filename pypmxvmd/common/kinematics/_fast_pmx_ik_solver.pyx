# cython: language_level=3
# cython: boundscheck=False
# cython: wraparound=False
# cython: cdivision=True
# cython: initializedcheck=False
# cython: nonecheck=False
# cython: infer_types=True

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


cdef class _NativeIkChain:
    """保存单条 IK 链的只读 C 结构化拓扑与限位规划。"""

    cdef _NativeBoneNode *nodes
    cdef _NativeIkLink *links
    cdef int *update_orders
    cdef int num_nodes
    cdef int num_minimal
    cdef int num_links
    cdef int controller_pmx
    cdef int target_pmx
    cdef int target_local
    cdef int loop_count
    cdef double angle_limit
    cdef bint has_external_parent
    cdef tuple active_nodes_pmx
    cdef tuple minimal_union_pmx
    cdef tuple link_pmx

    def __cinit__(self):
        self.nodes = NULL
        self.links = NULL
        self.update_orders = NULL
        self.num_nodes = 0
        self.num_minimal = 0
        self.num_links = 0
        self.controller_pmx = -1
        self.target_pmx = -1
        self.target_local = -1
        self.loop_count = 0
        self.angle_limit = 0.0
        self.has_external_parent = False

    def __dealloc__(self):
        if self.nodes != NULL:
            free(self.nodes)
            self.nodes = NULL
        if self.links != NULL:
            free(self.links)
            self.links = NULL
        if self.update_orders != NULL:
            free(self.update_orders)
            self.update_orders = NULL


cdef class _NativeSkeletonPlan:
    """为只读 PmxSkeleton 编译所有静态支持 IK 链的原生 C 规划。"""

    cdef dict chains
    cdef int max_nodes
    cdef int max_links

    def __init__(self, skeleton):
        self.chains = {}
        self.max_nodes = 0
        self.max_links = 0
        bones = skeleton.bones
        unit_fixed = skeleton._unit_fixed_axis
        ik_static = skeleton._ik_static_supported
        ik_minimal_orders = skeleton._ik_minimal_orders
        ik_minimal_union = skeleton._ik_minimal_union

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

            # 构造本链紧凑局部索引空间: 0..U-1 为 minimal_union, U..N-1 为外部边界依赖。
            active_list = list(minimal_union)
            pmx_to_local = {pmx_idx: i for i, pmx_idx in enumerate(active_list)}
            has_ext = False
            for pmx_idx in minimal_union:
                b = bones[pmx_idx]
                if b.external_parent_index is not None:
                    has_ext = True
                p_idx = b.parent_index
                if p_idx >= 0 and p_idx not in pmx_to_local:
                    pmx_to_local[p_idx] = len(active_list)
                    active_list.append(p_idx)
                inh_idx = b.inherit_parent_index
                if inh_idx is not None and inh_idx >= 0 and inh_idx not in pmx_to_local:
                    pmx_to_local[inh_idx] = len(active_list)
                    active_list.append(inh_idx)

            plan = _NativeIkChain()
            plan.controller_pmx = controller
            plan.target_pmx = target
            plan.target_local = pmx_to_local[target]
            plan.loop_count = chain_bone.ik_loop_count or 0
            plan.angle_limit = chain_bone.ik_angle_limit or 0.0
            plan.has_external_parent = has_ext
            plan.num_minimal = len(minimal_union)
            plan.num_nodes = len(active_list)
            plan.num_links = len(links_py)
            plan.active_nodes_pmx = tuple(active_list)
            plan.minimal_union_pmx = minimal_union
            plan.link_pmx = tuple(link.bone_index for link in links_py)

            plan.nodes = <_NativeBoneNode *>calloc(
                plan.num_nodes, sizeof(_NativeBoneNode)
            )
            plan.links = <_NativeIkLink *>calloc(
                plan.num_links, sizeof(_NativeIkLink)
            )
            if plan.nodes == NULL or plan.links == NULL:
                raise MemoryError("无法分配原生 IK 骨架规划内存")

            for i, pmx_idx in enumerate(active_list):
                b = bones[pmx_idx]
                plan.nodes[i].pmx_index = pmx_idx
                p_idx = b.parent_index
                plan.nodes[i].parent_local = (
                    pmx_to_local[p_idx] if p_idx >= 0 and p_idx in pmx_to_local else -1
                )
                inh_idx = b.inherit_parent_index
                if inh_idx is not None and inh_idx >= 0 and inh_idx in pmx_to_local:
                    plan.nodes[i].inherit_local_idx = pmx_to_local[inh_idx]
                else:
                    plan.nodes[i].inherit_local_idx = -1
                flags = 0
                if b.inherit_rot:
                    flags |= _FLAG_INHERIT_ROT
                if b.inherit_trans:
                    flags |= _FLAG_INHERIT_TRANS
                if b.inherit_local:
                    flags |= _FLAG_INHERIT_LOCAL
                if b.fixed_axis is not None:
                    uf = unit_fixed.get(pmx_idx)
                    if uf is None:
                        plan.has_external_parent = True
                    else:
                        flags |= _FLAG_FIXED_AXIS
                        plan.nodes[i].unit_fixed_axis = _vec3_make(uf[0], uf[1], uf[2])
                plan.nodes[i].flags = flags
                plan.nodes[i].inherit_ratio = b.inherit_ratio or 0.0
                ro = b.rest_offset
                plan.nodes[i].rest_offset = _vec3_make(ro[0], ro[1], ro[2])
                pos = b.position
                plan.nodes[i].position = _vec3_make(pos[0], pos[1], pos[2])

            flat_updates = []
            for j, link in enumerate(links_py):
                l_pmx = link.bone_index
                plan.links[j].bone_local = pmx_to_local[l_pmx]
                low = link.limit_min
                high = link.limit_max
                if low is not None and high is not None:
                    plan.links[j].has_limits = 1
                    m0 = 1 if high[0] - low[0] > _C_EPS else 0
                    m1 = 1 if high[1] - low[1] > _C_EPS else 0
                    m2 = 1 if high[2] - low[2] > _C_EPS else 0
                    plan.links[j].movable_count = m0 + m1 + m2
                    plan.links[j].single_axis = 0 if m0 else (1 if m1 else 2)
                    plan.links[j].limit_min = _vec3_make(low[0], low[1], low[2])
                    plan.links[j].limit_max = _vec3_make(high[0], high[1], high[2])
                else:
                    plan.links[j].has_limits = 0
                    plan.links[j].movable_count = -1
                    plan.links[j].single_axis = -1
                ord_tuple = minimal_orders[l_pmx]
                plan.links[j].update_offset = len(flat_updates)
                plan.links[j].update_len = len(ord_tuple)
                for item_pmx in ord_tuple:
                    flat_updates.append(pmx_to_local[item_pmx])

            if flat_updates:
                plan.update_orders = <int *>malloc(len(flat_updates) * sizeof(int))
                if plan.update_orders == NULL:
                    raise MemoryError("无法分配原生 IK 更新序列内存")
                for i, loc in enumerate(flat_updates):
                    plan.update_orders[i] = loc

            self.chains[controller] = plan
            if plan.num_nodes > self.max_nodes:
                self.max_nodes = plan.num_nodes
            if plan.num_links > self.max_links:
                self.max_links = plan.num_links


cdef class _NativeIkWorkspace:
    """挂在 PmxPoseEvaluator 上的可复用原生 C 工作缓冲,执行零回调 CCD 求解。"""

    cdef _NativeSkeletonPlan _plan
    cdef int _cap_nodes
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
    cdef Vec3C *_angles
    cdef QuatC *_saved

    def __cinit__(self, _NativeSkeletonPlan plan):
        self._plan = plan
        self._cap_nodes = plan.max_nodes if plan.max_nodes > 0 else 1
        self._cap_links = plan.max_links if plan.max_links > 0 else 1
        self._local_trans = <Vec3C *>malloc(self._cap_nodes * sizeof(Vec3C))
        self._local_rot = <QuatC *>malloc(self._cap_nodes * sizeof(QuatC))
        self._model_trans = <Vec3C *>malloc(self._cap_nodes * sizeof(Vec3C))
        self._model_rot = <QuatC *>malloc(self._cap_nodes * sizeof(QuatC))
        self._base_trans = <Vec3C *>malloc(self._cap_nodes * sizeof(Vec3C))
        self._base_rot = <QuatC *>malloc(self._cap_nodes * sizeof(QuatC))
        self._has_base = <unsigned char *>malloc(self._cap_nodes * sizeof(unsigned char))
        self._ik_rot = <QuatC *>malloc(self._cap_nodes * sizeof(QuatC))
        self._has_ik = <unsigned char *>malloc(self._cap_nodes * sizeof(unsigned char))
        self._angles = <Vec3C *>malloc(self._cap_links * sizeof(Vec3C))
        self._saved = <QuatC *>malloc(self._cap_links * sizeof(QuatC))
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
            or self._angles == NULL
            or self._saved == NULL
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
        if self._angles != NULL:
            free(self._angles)
        if self._saved != NULL:
            free(self._saved)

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
        cdef _NativeIkChain chain = self._plan.chains.get(controller_index)
        cdef int num_nodes
        cdef int num_minimal
        cdef int num_links
        cdef int target_local
        cdef int loop_count
        cdef double step
        cdef int i
        cdef int j
        cdef int u
        cdef int pmx_idx
        cdef tuple t_obj
        cdef tuple r_obj
        cdef object base_obj
        cdef object ik_obj
        cdef Vec3C controller_pos
        cdef double initial_residual = 0.0
        cdef double final_residual = 0.0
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
        cdef int err = 0
        cdef int it
        cdef Vec3C zero_v = _vec3_make(0.0, 0.0, 0.0)
        cdef QuatC id_q = _quat_identity()
        cdef Vec3C bounded
        cdef _NativeBoneNode *nodes
        cdef _NativeIkLink *links
        cdef int *update_orders
        cdef Vec3C *local_trans = self._local_trans
        cdef QuatC *local_rot = self._local_rot
        cdef Vec3C *model_trans = self._model_trans
        cdef QuatC *model_rot = self._model_rot
        cdef Vec3C *base_trans = self._base_trans
        cdef QuatC *base_rot = self._base_rot
        cdef unsigned char *has_base = self._has_base
        cdef QuatC *ik_rot = self._ik_rot
        cdef unsigned char *has_ik = self._has_ik
        cdef Vec3C *angles = self._angles
        cdef QuatC *saved = self._saved

        if chain is None or chain.has_external_parent:
            return None

        num_nodes = chain.num_nodes
        num_minimal = chain.num_minimal
        num_links = chain.num_links
        target_local = chain.target_local
        loop_count = chain.loop_count
        step = chain.angle_limit
        nodes = chain.nodes
        links = chain.links
        update_orders = chain.update_orders

        t_obj = model_trans_list[controller_index]
        controller_pos = _vec3_make(t_obj[0], t_obj[1], t_obj[2])

        # 仅拷贝本链 active_nodes (4-12 骨) 进入 C 扁平工作缓冲。
        for i in range(num_nodes):
            pmx_idx = nodes[i].pmx_index
            t_obj = local_trans_list[pmx_idx]
            r_obj = local_rot_list[pmx_idx]
            local_trans[i] = _vec3_make(t_obj[0], t_obj[1], t_obj[2])
            local_rot[i] = _quat_make(r_obj[0], r_obj[1], r_obj[2], r_obj[3])
            t_obj = model_trans_list[pmx_idx]
            r_obj = model_rot_list[pmx_idx]
            model_trans[i] = _vec3_make(t_obj[0], t_obj[1], t_obj[2])
            model_rot[i] = _quat_make(r_obj[0], r_obj[1], r_obj[2], r_obj[3])
            if i < num_minimal:
                base_obj = base_map.get(pmx_idx)
                if base_obj is None:
                    has_base[i] = 0
                    base_trans[i] = zero_v
                    base_rot[i] = id_q
                else:
                    has_base[i] = 1
                    t_obj = base_obj.translation
                    r_obj = base_obj.rotation
                    base_trans[i] = _vec3_make(t_obj[0], t_obj[1], t_obj[2])
                    base_rot[i] = _quat_make(r_obj[0], r_obj[1], r_obj[2], r_obj[3])
                ik_obj = local_ik_map.get(pmx_idx)
                if ik_obj is None:
                    has_ik[i] = 0
                    ik_rot[i] = id_q
                else:
                    has_ik[i] = 1
                    r_obj = <tuple>ik_obj
                    ik_rot[i] = _quat_make(r_obj[0], r_obj[1], r_obj[2], r_obj[3])

        with nogil:
            initial_residual = c_sqrt(_vec3_dist_sq(controller_pos, model_trans[target_local]))
            for j in range(num_links):
                if links[j].has_limits != 0:
                    u = links[j].bone_local
                    bounded = _limit_angles_c(
                        local_rot[u],
                        links[j].limit_min,
                        links[j].limit_max,
                        zero_v,
                    )
                    angles[j] = bounded
                    _apply_local_c(
                        j,
                        local_rot[u],
                        _euler_xyz_c(bounded),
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
                        &err,
                    )
                    if err != 0:
                        break
            if err == 0:
                for j in range(num_links):
                    u = links[j].bone_local
                    saved[j] = ik_rot[u] if has_ik[u] != 0 else id_q
                best_sq = _vec3_dist_sq(controller_pos, model_trans[target_local])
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
                            controller_pos,
                            target_local,
                            j,
                            step,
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
                            angles,
                            &err,
                        )
                        if err != 0:
                            break
                        dirty_since_save = True
                        residual_sq = _vec3_dist_sq(
                            controller_pos, model_trans[target_local]
                        )
                        if residual_sq < best_sq:
                            best_sq = residual_sq
                            best = c_sqrt(residual_sq)
                            for i in range(num_links):
                                u = links[i].bone_local
                                saved[i] = ik_rot[u] if has_ik[u] != 0 else id_q
                            dirty_since_save = False
                            if best_sq <= tolerance_sq:
                                break
                    if err != 0:
                        break
                    seed = -1
                    if previous - best <= _C_EPS:
                        if not tried_fold and iterations < loop_count and num_links > 1:
                            tried_fold = True
                            seed = _seed_fold_c(
                                target_local,
                                num_links,
                                step,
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
                                angles,
                                &err,
                            )
                            if err != 0:
                                break
                            if seed >= 0:
                                dirty_since_save = True
                                continue
                        reason = _REASON_STALLED
                        break
                if err == 0:
                    if dirty_since_save:
                        for j in range(num_links):
                            u = links[j].bone_local
                            ik_rot[u] = saved[j]
                            has_ik[u] = 1
                        for i in range(num_minimal):
                            _compute_bone_c(
                                i,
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
                                &err,
                            )
                            if err != 0:
                                break
                    if err == 0:
                        if best <= tolerance:
                            reason = _REASON_CONVERGED
                        final_residual = c_sqrt(
                            _vec3_dist_sq(controller_pos, model_trans[target_local])
                        )

        if err != 0:
            raise ValueError("原生 IK 数值归一化遇到零长度向量或四元数")

        # 仅写回本链 links 的局部 IK 旋转与 minimal_union 的扁平变换。
        for j in range(num_links):
            u = links[j].bone_local
            if has_ik[u] != 0:
                local_ik_map[nodes[u].pmx_index] = (
                    ik_rot[u].x,
                    ik_rot[u].y,
                    ik_rot[u].z,
                    ik_rot[u].w,
                )
        for i in range(num_minimal):
            pmx_idx = nodes[i].pmx_index
            local_trans_list[pmx_idx] = (
                local_trans[i].x,
                local_trans[i].y,
                local_trans[i].z,
            )
            local_rot_list[pmx_idx] = (
                local_rot[i].x,
                local_rot[i].y,
                local_rot[i].z,
                local_rot[i].w,
            )
            model_trans_list[pmx_idx] = (
                model_trans[i].x,
                model_trans[i].y,
                model_trans[i].z,
            )
            model_rot_list[pmx_idx] = (
                model_rot[i].x,
                model_rot[i].y,
                model_rot[i].z,
                model_rot[i].w,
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
