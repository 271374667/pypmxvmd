# cython: language_level=3
# cython: boundscheck=False
# cython: wraparound=False
# cython: cdivision=True
# cython: initializedcheck=False
# cython: nonecheck=False
# cython: infer_types=True

from libc.math cimport acos as c_acos, fabs as c_fabs, hypot as c_hypot, sin as c_sin

include "pmx_ik_solver.py"

from .pmx_ik_solver import PmxIkResult as PmxIkResult


cdef inline tuple _unit_quaternion(tuple rotation):
    cdef double x = rotation[0]
    cdef double y = rotation[1]
    cdef double z = rotation[2]
    cdef double w = rotation[3]
    cdef double length = c_hypot(c_hypot(x, y), c_hypot(z, w))
    if length == 0:
        raise ValueError("四元数长度为零")
    return x / length, y / length, z / length, w / length


cdef inline tuple _multiply_unit(tuple left, tuple right):
    cdef double x = left[0]
    cdef double y = left[1]
    cdef double z = left[2]
    cdef double w = left[3]
    cdef double a = right[0]
    cdef double b = right[1]
    cdef double c = right[2]
    cdef double d = right[3]
    cdef tuple product = (
        w * a + x * d + y * c - z * b,
        w * b - x * c + y * d + z * a,
        w * c + x * b - y * a + z * d,
        w * d - x * a - y * b - z * c,
    )
    return _unit_quaternion(product)


cdef inline tuple _rotate_vector(tuple rotation, tuple vector):
    cdef double x = rotation[0]
    cdef double y = rotation[1]
    cdef double z = rotation[2]
    cdef double w = rotation[3]
    cdef double vx = vector[0]
    cdef double vy = vector[1]
    cdef double vz = vector[2]
    cdef double ix = w * vx + y * vz - z * vy
    cdef double iy = w * vy - x * vz + z * vx
    cdef double iz = w * vz + x * vy - y * vx
    cdef double iw = -x * vx - y * vy - z * vz
    return (
        iw * -x + ix * w + iy * -z - iz * -y,
        iw * -y - ix * -z + iy * w + iz * -x,
        iw * -z + ix * -y - iy * -x + iz * w,
    )


cdef inline tuple _between_vectors(tuple first, tuple second):
    cdef double x = first[0]
    cdef double y = first[1]
    cdef double z = first[2]
    cdef double a = second[0]
    cdef double b = second[1]
    cdef double c = second[2]
    cdef double first_length = c_hypot(c_hypot(x, y), z)
    cdef double second_length = c_hypot(c_hypot(a, b), c)
    cdef double ux
    cdef double uy
    cdef double uz
    cdef double vx
    cdef double vy
    cdef double vz
    cdef double dot
    cdef double ax
    cdef double ay
    cdef double az
    if first_length == 0 or second_length == 0:
        raise ValueError("方向向量长度为零")
    ux = x / first_length
    uy = y / first_length
    uz = z / first_length
    vx = a / second_length
    vy = b / second_length
    vz = c / second_length
    dot = ux * vx + uy * vy + uz * vz
    if dot <= -1 + 1e-12:
        if c_fabs(ux) < 0.9:
            ax, ay, az = 0.0, uz, -uy
        else:
            ax, ay, az = -uz, 0.0, ux
        first_length = c_hypot(c_hypot(ax, ay), az)
        return ax / first_length, ay / first_length, az / first_length, 0.0
    return _unit_quaternion(
        (
            uy * vz - uz * vy,
            uz * vx - ux * vz,
            ux * vy - uy * vx,
            1 + dot,
        )
    )


cdef inline tuple _slerp_identity(tuple rotation, double weight):
    cdef tuple normalized = _unit_quaternion(rotation)
    cdef double x = normalized[0]
    cdef double y = normalized[1]
    cdef double z = normalized[2]
    cdef double w = normalized[3]
    cdef double dot = w
    cdef double low
    cdef double high
    cdef double angle
    cdef double divisor
    if dot < 0:
        x = -x
        y = -y
        z = -z
        w = -w
        dot = -dot
    if dot > 0.9995:
        low = 1 - weight
        high = weight
    else:
        angle = c_acos(dot)
        divisor = c_sin(angle)
        low = c_sin((1 - weight) * angle) / divisor
        high = c_sin(weight * angle) / divisor
    return _unit_quaternion(
        (x * high, y * high, z * high, 1 * low + w * high)
    )


class _FastPmxIkSolver(PmxIkSolver):
    """在 Python 姿态回调之外编译 CCD 的向量与四元数内核。"""

    def _distance(self, int first, int second):
        cdef tuple left = self._position(first)
        cdef tuple right = self._position(second)
        cdef double dx = left[0] - right[0]
        cdef double dy = left[1] - right[1]
        cdef double dz = left[2] - right[2]
        return c_hypot(c_hypot(dx, dy), dz)

    def _apply_local(self, int index, tuple current, tuple desired):
        cdef tuple inverse = (-current[0], -current[1], -current[2], current[3])
        cdef tuple increment = _multiply_unit(desired, inverse)
        cdef tuple previous = self._rotations.get(index, _IDENTITY)
        self._rotations[index] = _multiply_unit(increment, previous)
        self._update(index)

    def _step(self, int controller, int target, link, double step, dict angles):
        cdef int index
        cdef tuple pivot
        cdef tuple parent_rotation
        cdef tuple target_position
        cdef tuple controller_position
        cdef tuple inverse
        cdef tuple first
        cdef tuple second
        cdef tuple current
        cdef tuple rotation
        cdef tuple delta
        cdef tuple desired
        cdef object low
        cdef object high
        cdef object bounded
        cdef double angle_size
        cdef double fraction
        cdef double dot
        cdef int axis
        if step <= _EPS:
            return
        index = link.bone_index
        pivot = self._position(index)
        current = self._local_rotation(index)
        parent_rotation = self._parent_rotation(index)
        target_position = self._position(target)
        controller_position = self._position(controller)
        inverse = (
            -parent_rotation[0],
            -parent_rotation[1],
            -parent_rotation[2],
            parent_rotation[3],
        )
        first = _rotate_vector(
            inverse,
            (
                target_position[0] - pivot[0],
                target_position[1] - pivot[1],
                target_position[2] - pivot[2],
            ),
        )
        second = _rotate_vector(
            inverse,
            (
                controller_position[0] - pivot[0],
                controller_position[1] - pivot[1],
                controller_position[2] - pivot[2],
            ),
        )
        if min(
            c_hypot(c_hypot(first[0], first[1]), first[2]),
            c_hypot(c_hypot(second[0], second[1]), second[2]),
        ) <= _EPS:
            return
        low = link.limit_min
        high = link.limit_max
        if low is not None and high is not None:
            m0 = high[0] - low[0] > _EPS
            m1 = high[1] - low[1] > _EPS
            m2 = high[2] - low[2] > _EPS
            movable_count = m0 + m1 + m2
            if movable_count == 0:
                return
            if movable_count == 1:
                axis = 0 if m0 else (1 if m1 else 2)
                angle = self._hinge(
                    first, second, angles[index], axis, low, high, step
                )
                angles[index] = angle
                self._apply_local(index, current, Math.euler_xyz(angle))
                return
        rotation = _between_vectors(first, second)
        angle_size = 2 * c_acos(min(c_fabs(rotation[3]), 1.0))
        if angle_size <= _EPS:
            return
        fraction = min(1.0, step / angle_size)
        for _ in range(16):
            delta = _slerp_identity(rotation, fraction)
            desired = _multiply_unit(delta, current)
            if low is not None and high is not None:
                bounded = Math.limit_angles(desired, low, high, angles[index])
                desired = Math.euler_xyz(bounded)
                dot = c_fabs(
                    current[0] * desired[0]
                    + current[1] * desired[1]
                    + current[2] * desired[2]
                    + current[3] * desired[3]
                )
                if 2 * c_acos(min(dot, 1.0)) > step + 1e-9:
                    fraction /= 2
                    continue
                angles[index] = bounded
            self._apply_local(index, current, desired)
            break


PmxIkSolver = _FastPmxIkSolver
