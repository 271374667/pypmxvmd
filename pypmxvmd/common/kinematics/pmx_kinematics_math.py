"""定义 PMX 姿态计算复用的 xyzw 变换运算。"""

from math import acos, asin, atan2, cos, hypot, pi, sin, sqrt, tau

from ..vmd.vmd_frame_codec import Quaternion, Vec3

_INV_TAU = 1.0 / tau
_NORM_SQ_MIN = 1e-100
_NORM_SQ_MAX = 1e100


class PmxKinematicsMath:
    """提供 PMX 原生坐标中的刚性变换组合。

    Note:
        本类面向已完成边界校验的骨架与姿态内部运算,省略重复的类型与有限性扫描。
        所有公开入口(如 `PmxTransform`、`PmxPoseInput`、`VmdRotation`)仍保留严格校验。
    """

    @staticmethod
    def add(left: Vec3, right: Vec3) -> Vec3:
        """逐分量相加两个三维向量。"""
        return left[0] + right[0], left[1] + right[1], left[2] + right[2]

    @staticmethod
    def subtract(left: Vec3, right: Vec3) -> Vec3:
        """逐分量相减。"""
        return left[0] - right[0], left[1] - right[1], left[2] - right[2]

    @staticmethod
    def scale(vector: Vec3, factor: float) -> Vec3:
        """按系数缩放向量。"""
        return vector[0] * factor, vector[1] * factor, vector[2] * factor

    @staticmethod
    def dot(left: Vec3, right: Vec3) -> float:
        """计算两个三维向量的点积。"""
        return left[0] * right[0] + left[1] * right[1] + left[2] * right[2]

    @staticmethod
    def cross(left: Vec3, right: Vec3) -> Vec3:
        """计算两个三维向量的叉积。"""
        x, y, z = left
        a, b, c = right
        return y * c - z * b, z * a - x * c, x * b - y * a

    @staticmethod
    def conjugate(rotation: Quaternion) -> Quaternion:
        """返回单位四元数的逆旋转。"""
        return -rotation[0], -rotation[1], -rotation[2], rotation[3]

    @staticmethod
    def unit_vector(vector: Vec3) -> Vec3:
        """将已校验的非零三维向量单位化。"""
        x, y, z = vector
        norm_sq = x * x + y * y + z * z
        if norm_sq == 0.0:
            raise ValueError("方向向量长度为零")
        inv = (
            1.0 / sqrt(norm_sq)
            if _NORM_SQ_MIN < norm_sq < _NORM_SQ_MAX
            else 1.0 / hypot(x, y, z)
        )
        return x * inv, y * inv, z * inv

    @staticmethod
    def unit_quaternion(rotation: Quaternion) -> Quaternion:
        """将已校验的非零 xyzw 四元数单位化。"""
        x, y, z, w = rotation
        norm_sq = x * x + y * y + z * z + w * w
        if norm_sq == 0.0:
            raise ValueError("四元数长度为零")
        inv = (
            1.0 / sqrt(norm_sq)
            if _NORM_SQ_MIN < norm_sq < _NORM_SQ_MAX
            else 1.0 / hypot(x, y, z, w)
        )
        return x * inv, y * inv, z * inv, w * inv

    @staticmethod
    def axis_angle(axis: Vec3, angle: float) -> Quaternion:
        """由单位轴和弧度构造四元数。"""
        x, y, z = axis
        half = angle * 0.5
        sine = sin(half)
        return x * sine, y * sine, z * sine, cos(half)

    @staticmethod
    def fixed_axis_unit(rotation: Quaternion, unit_axis: Vec3) -> Quaternion:
        """取四元数绕已单位化固定轴的扭转分量。"""
        dx, dy, dz = unit_axis
        projection = rotation[0] * dx + rotation[1] * dy + rotation[2] * dz
        w = rotation[3]
        length = hypot(projection, w)
        if length < 1e-12:
            return 0.0, 0.0, 0.0, 1.0
        scale = projection / length
        return dx * scale, dy * scale, dz * scale, w / length

    @classmethod
    def fixed_axis(cls, rotation: Quaternion, axis: Vec3) -> Quaternion:
        """取四元数绕指定固定轴的扭转分量。"""
        return cls.fixed_axis_unit(rotation, cls.unit_vector(axis))

    @staticmethod
    def euler_xyz(angles: Vec3) -> Quaternion:
        """按 X、Y、Z 顺序施加以弧度表示的外禀旋转。"""
        hx = angles[0] * 0.5
        hy = angles[1] * 0.5
        hz = angles[2] * 0.5
        sx = sin(hx)
        cx = cos(hx)
        sy = sin(hy)
        cy = cos(hy)
        sz = sin(hz)
        cz = cos(hz)
        # 等价于 qz * (qy * qx) 的闭式展开,天然保持单位长度。
        return (
            cz * cy * sx - sz * sy * cx,
            cz * sy * cx + sz * cy * sx,
            sz * cy * cx - cz * sy * sx,
            cz * cy * cx + sz * sy * sx,
        )

    @staticmethod
    def _euler_angles(rotation: Quaternion, previous: Vec3) -> Vec3:
        x, y, z, w = rotation
        middle = 2.0 * (w * y - z * x)
        if abs(middle) >= 1.0 - 1e-12:
            # 奇异位置保留上一轮的 Z 角并求对应的 X 角。
            sign = 1.0 if middle > 0.0 else -1.0
            prev_z = previous[2]
            return 2.0 * atan2(x, w) + sign * prev_z, sign * (pi * 0.5), prev_z
        return (
            atan2(2.0 * (w * x + y * z), 1.0 - 2.0 * (x * x + y * y)),
            asin(middle),
            atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z)),
        )

    @staticmethod
    def _clamp_axis(
        angle: float, lower: float, upper: float, old: float
    ) -> tuple[float, float, float]:
        # 同一个旋转可有多个相差整圈的角度表示,选越界最小且离上一轮最近者。
        near = angle + round((old - angle) * _INV_TAU) * tau
        middle = (lower + upper) * 0.5
        in_range = angle + round((middle - angle) * _INV_TAU) * tau

        near_out = lower - near
        if near - upper > near_out:
            near_out = near - upper
        if near_out < 0.0:
            near_out = 0.0

        range_out = lower - in_range
        if in_range - upper > range_out:
            range_out = in_range - upper
        if range_out < 0.0:
            range_out = 0.0

        if range_out < near_out or (
            range_out == near_out and abs(in_range - old) < abs(near - old)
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
        return bounded, d_out * d_out, d_old * d_old

    @classmethod
    def limit_angles(
        cls, rotation: Quaternion, low: Vec3, high: Vec3, previous: Vec3
    ) -> Vec3:
        """选取接近上一轮的等价角度并夹在指定区间。"""
        x, y, z = cls._euler_angles(rotation, previous)
        lx, ly, lz = low
        hx, hy, hz = high
        ox, oy, oz = previous

        b0x, o0x, c0x = cls._clamp_axis(x, lx, hx, ox)
        b0y, o0y, c0y = cls._clamp_axis(y, ly, hy, oy)
        b0z, o0z, c0z = cls._clamp_axis(z, lz, hz, oz)
        out0 = o0x + o0y + o0z
        chg0 = c0x + c0y + c0z

        b1x, o1x, c1x = cls._clamp_axis(x + pi, lx, hx, ox)
        b1y, o1y, c1y = cls._clamp_axis(pi - y, ly, hy, oy)
        b1z, o1z, c1z = cls._clamp_axis(z + pi, lz, hz, oz)
        out1 = o1x + o1y + o1z
        chg1 = c1x + c1y + c1z

        if out1 < out0 or (
            out1 == out0
            and (chg1 < chg0 or (chg1 == chg0 and (b1x, b1y, b1z) < (b0x, b0y, b0z)))
        ):
            return b1x, b1y, b1z
        return b0x, b0y, b0z

    @staticmethod
    def multiply(left: Quaternion, right: Quaternion) -> Quaternion:
        """先应用右侧四元数再应用左侧四元数并归一化。"""
        x, y, z, w = left
        a, b, c, d = right
        rx = w * a + x * d + y * c - z * b
        ry = w * b - x * c + y * d + z * a
        rz = w * c + x * b - y * a + z * d
        rw = w * d - x * a - y * b - z * c
        norm_sq = rx * rx + ry * ry + rz * rz + rw * rw
        if norm_sq == 0.0:
            raise ValueError("四元数长度为零")
        inv = (
            1.0 / sqrt(norm_sq)
            if _NORM_SQ_MIN < norm_sq < _NORM_SQ_MAX
            else 1.0 / hypot(rx, ry, rz, rw)
        )
        return rx * inv, ry * inv, rz * inv, rw * inv

    @staticmethod
    def rotate(rotation: Quaternion, vector: Vec3) -> Vec3:
        """用 xyzw 单位四元数旋转向量(2 倍叉积等价公式)。"""
        qx, qy, qz, qw = rotation
        vx, vy, vz = vector
        tx = 2.0 * (qy * vz - qz * vy)
        ty = 2.0 * (qz * vx - qx * vz)
        tz = 2.0 * (qx * vy - qy * vx)
        return (
            vx + qw * tx + (qy * tz - qz * ty),
            vy + qw * ty + (qz * tx - qx * tz),
            vz + qw * tz + (qx * ty - qy * tx),
        )

    @classmethod
    def between(cls, first: Vec3, second: Vec3) -> Quaternion:
        """返回把第一个方向转到第二个方向的最短旋转(已校验非零向量)。"""
        ux, uy, uz = cls.unit_vector(first)
        vx, vy, vz = cls.unit_vector(second)
        dot = ux * vx + uy * vy + uz * vz
        if dot <= -1.0 + 1e-12:
            # 正对反向时以确定性的正交向量选定旋转轴。
            ax, ay, az = (0.0, uz, -uy) if abs(ux) < 0.9 else (-uz, 0.0, ux)
            nx, ny, nz = cls.unit_vector((ax, ay, az))
            return nx, ny, nz, 0.0
        return cls.unit_quaternion(
            (uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx, 1.0 + dot)
        )

    @classmethod
    def slerp_identity(cls, rotation: Quaternion, weight: float) -> Quaternion:
        """从单位四元数向目标四元数沿最短弧球面插值。"""
        x, y, z, w = cls.unit_quaternion(rotation)
        dot = w
        if dot < 0.0:
            x, y, z, w, dot = -x, -y, -z, -w, -dot
        if dot > 0.9995:
            low = 1.0 - weight
            high = weight
        else:
            angle = acos(dot)
            divisor = sin(angle)
            low = sin((1.0 - weight) * angle) / divisor
            high = sin(weight * angle) / divisor
        return cls.unit_quaternion((x * high, y * high, z * high, low + w * high))

    @staticmethod
    def compose(
        parent_translation: Vec3,
        parent_rotation: Quaternion,
        local_translation: Vec3,
        local_rotation: Quaternion,
    ) -> tuple[Vec3, Quaternion]:
        """将局部刚性变换组合到父级模型空间。"""
        qx, qy, qz, qw = parent_rotation
        vx, vy, vz = local_translation
        tx = 2.0 * (qy * vz - qz * vy)
        ty = 2.0 * (qz * vx - qx * vz)
        tz = 2.0 * (qx * vy - qy * vx)
        translation = (
            parent_translation[0] + vx + qw * tx + (qy * tz - qz * ty),
            parent_translation[1] + vy + qw * ty + (qz * tx - qx * tz),
            parent_translation[2] + vz + qw * tz + (qx * ty - qy * tx),
        )
        a, b, c, d = local_rotation
        rx = qw * a + qx * d + qy * c - qz * b
        ry = qw * b - qx * c + qy * d + qz * a
        rz = qw * c + qx * b - qy * a + qz * d
        rw = qw * d - qx * a - qy * b - qz * c
        norm_sq = rx * rx + ry * ry + rz * rz + rw * rw
        if norm_sq == 0.0:
            raise ValueError("四元数长度为零")
        inv = (
            1.0 / sqrt(norm_sq)
            if _NORM_SQ_MIN < norm_sq < _NORM_SQ_MAX
            else 1.0 / hypot(rx, ry, rz, rw)
        )
        return translation, (rx * inv, ry * inv, rz * inv, rw * inv)
