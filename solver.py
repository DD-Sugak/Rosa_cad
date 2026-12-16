"""Процессор (решатель МКЭ методом перемещений) и вычислительное ядро постпроцессора ROSA CAD."""
import math
from config import validate_project


def solve_gaussian(matrix_a, vector_b):
    """Решение СЛАУ [A]{Delta} = {b} методом Гаусса с выбором главного элемента по столбцу."""
    n = len(vector_b)
    if n == 0:
        return []
    a = [list(map(float, row)) for row in matrix_a]
    b = list(map(float, vector_b))

    # Scaled partial pivoting: absolute thresholds fail for engineering
    # systems whose stiffnesses can differ by many orders of magnitude.
    row_scales = [max((abs(v) for v in row), default=0.0) for row in a]
    eps = 10.0 * math.ulp(1.0)
    for k in range(n):
        candidates = [i for i in range(k, n) if row_scales[i] > 0.0]
        if not candidates:
            raise ValueError("Глобальная матрица жёсткости вырождена. Проверьте закрепления и жёсткости стержней.")
        pivot_row = max(candidates, key=lambda i: abs(a[i][k]) / row_scales[i])
        if abs(a[pivot_row][k]) <= eps * row_scales[pivot_row]:
            raise ValueError("Глобальная матрица жёсткости вырождена или плохо обусловлена. Проверьте закрепления и параметры стержней.")
        if pivot_row != k:
            a[k], a[pivot_row] = a[pivot_row], a[k]
            b[k], b[pivot_row] = b[pivot_row], b[k]
            row_scales[k], row_scales[pivot_row] = row_scales[pivot_row], row_scales[k]

        pivot = a[k][k]
        for i in range(k + 1, n):
            factor = a[i][k] / pivot
            if factor != 0.0:
                for j in range(k, n):
                    a[i][j] -= factor * a[k][j]
                b[i] -= factor * b[k]

    x = [0.0] * n
    for i in range(n - 1, -1, -1):
        s = sum(a[i][j] * x[j] for j in range(i + 1, n))
        if abs(a[i][i]) <= eps * row_scales[i]:
            raise ValueError("Матрица жёсткости вырождена при обратном ходе метода Гаусса.")
        x[i] = (b[i] - s) / a[i][i]
    return x


class RosaSolver:
    """Линейный статический расчёт плоской стержневой системы (растяжение-сжатие)."""

    def __init__(self, project):
        validate_project(project)
        self.project = project
        self.rods = project["rods"]
        self.nodes = project["nodes"]
        self.n_rods = len(self.rods)
        self.n_nodes = len(self.nodes)

    def solve(self):
        n = self.n_nodes
        # 1. Формирование глобальной матрицы реакций [A] и глобального вектора реакций {b}
        K = [[0.0] * n for _ in range(n)]
        b = [float(node["F"]) for node in self.nodes]

        rod_stiffnesses = []
        for p, rod in enumerate(self.rods):
            L = float(rod["L"])
            A = float(rod["A"])
            E = float(rod["E"])
            q = float(rod["q"])

            k_p = (E * A) / L
            rod_stiffnesses.append(k_p)

            # Локальная матрица жёсткости [k^p] = [[k_p, -k_p], [-k_p, k_p]]
            K[p][p] += k_p
            K[p][p + 1] -= k_p
            K[p + 1][p] -= k_p
            K[p + 1][p + 1] += k_p

            # Узловой эквивалент распределённой нагрузки {Q_p*} = {-qL/2, -qL/2}^T
            # В вектор {b} входит с обратным знаком: -Q* = +qL/2
            q_eq = 0.5 * q * L
            b[p] += q_eq
            b[p + 1] += q_eq

        # Сохраняем исходные [K_orig] и {b_orig} для вычисления опорных реакций R = [K_orig]{Delta} - {b_orig}
        K_orig = [row[:] for row in K]
        b_orig = b[:]

        # 2. Учёт кинематических граничных условий (жёсткие опоры: Delta_i = 0)
        for i, node in enumerate(self.nodes):
            if bool(node["support"]):
                for j in range(n):
                    K[i][j] = 0.0
                    K[j][i] = 0.0
                K[i][i] = 1.0
                b[i] = 0.0

        # 3. Расчёт вектора перемещений глобальных узлов {Delta}
        deltas = solve_gaussian(K, b)
        for i, node in enumerate(self.nodes):
            if bool(node["support"]):
                deltas[i] = 0.0

        # 4. Расчёт реакций в опорах
        reactions = []
        for i, node in enumerate(self.nodes):
            if bool(node["support"]):
                r_i = sum(K_orig[i][j] * deltas[j] for j in range(n)) - b_orig[i]
                reactions.append(r_i)
            else:
                reactions.append(0.0)

        # 5. Расчёт компонент НДС для каждого стержня
        rod_results = []
        global_x_offset = 0.0
        max_abs_N = 0.0
        max_abs_sigma = 0.0
        max_abs_u = max((abs(d) for d in deltas), default=0.0)
        all_safe = True

        for p, rod in enumerate(self.rods):
            L = float(rod["L"])
            A = float(rod["A"])
            E = float(rod["E"])
            sigma_allow = float(rod["sigma"])
            q = float(rod["q"])

            u0 = deltas[p]
            uL = deltas[p + 1]

            N0 = (E * A / L) * (uL - u0) + 0.5 * q * L
            NL = (E * A / L) * (uL - u0) - 0.5 * q * L
            sigma0 = N0 / A
            sigmaL = NL / A

            # Поиск экстремума перемещения u_p(x) внутри стержня (если q != 0)
            u_candidates = [(0.0, u0), (L, uL)]
            if abs(q) > 1e-18:
                # N_p(x) = 0 => (EA/L)(uL - u0) + qL/2 - q*x = 0
                x_ext = 0.5 * L + (E * A / (q * L)) * (uL - u0)
                if 0.0 < x_ext < L:
                    u_ext = self.eval_u(p, x_ext, deltas)
                    u_candidates.append((x_ext, u_ext))

            u_min_pair = min(u_candidates, key=lambda item: item[1])
            u_max_pair = max(u_candidates, key=lambda item: item[1])

            N_max_abs = max(abs(N0), abs(NL))
            sigma_max_abs = max(abs(sigma0), abs(sigmaL))
            u_rod_max_abs = max(abs(val) for _, val in u_candidates)

            max_abs_N = max(max_abs_N, N_max_abs)
            max_abs_sigma = max(max_abs_sigma, sigma_max_abs)
            max_abs_u = max(max_abs_u, u_rod_max_abs)

            utilization = sigma_max_abs / sigma_allow if sigma_allow > 0 else 0.0
            safety_factor = (sigma_allow / sigma_max_abs) if sigma_max_abs > 1e-18 else float("inf")
            is_safe = sigma_max_abs <= sigma_allow * (1.0 + 1e-12)
            if not is_safe:
                all_safe = False

            # Точки для построения графиков и эпюр (25 точек на стержень)
            num_pts = 25
            xs = [L * k / (num_pts - 1) for k in range(num_pts)]
            global_xs = [global_x_offset + x for x in xs]
            us = [self.eval_u(p, x, deltas) for x in xs]
            Ns = [self.eval_N(p, x, deltas) for x in xs]
            sigmas = [n_val / A for n_val in Ns]

            rod_results.append({
                "index": p,
                "L": L,
                "A": A,
                "E": E,
                "sigma_allow": sigma_allow,
                "q": q,
                "x_start": global_x_offset,
                "x_end": global_x_offset + L,
                "u0": u0,
                "uL": uL,
                "N0": N0,
                "NL": NL,
                "sigma0": sigma0,
                "sigmaL": sigmaL,
                "u_min": u_min_pair[1],
                "u_min_x": u_min_pair[0],
                "u_max": u_max_pair[1],
                "u_max_x": u_max_pair[0],
                "N_max_abs": N_max_abs,
                "sigma_max_abs": sigma_max_abs,
                "utilization": utilization,
                "safety_factor": safety_factor,
                "is_safe": is_safe,
                "xs": xs,
                "global_xs": global_xs,
                "us": us,
                "Ns": Ns,
                "sigmas": sigmas,
            })
            global_x_offset += L

        return {
            "deltas": deltas,
            "reactions": reactions,
            "K_global": K_orig,
            "b_global": b_orig,
            "rods": rod_results,
            "total_length": global_x_offset,
            "max_abs_N": max_abs_N,
            "max_abs_sigma": max_abs_sigma,
            "max_abs_u": max_abs_u,
            "all_safe": all_safe,
        }

    def eval_u(self, rod_idx, x, deltas):
        rod = self.rods[rod_idx]
        L = float(rod["L"])
        A = float(rod["A"])
        E = float(rod["E"])
        q = float(rod["q"])
        u0 = deltas[rod_idx]
        uL = deltas[rod_idx + 1]
        xi = x / L
        return u0 + xi * (uL - u0) + (q * L * L / (2.0 * E * A)) * xi * (1.0 - xi)

    def eval_N(self, rod_idx, x, deltas):
        rod = self.rods[rod_idx]
        L = float(rod["L"])
        A = float(rod["A"])
        E = float(rod["E"])
        q = float(rod["q"])
        u0 = deltas[rod_idx]
        uL = deltas[rod_idx + 1]
        xi = x / L
        return (E * A / L) * (uL - u0) + 0.5 * q * L * (1.0 - 2.0 * xi)

    def eval_section(self, rod_idx, x, deltas):
        """Расчёт N_x, sigma_x, u_x в конкретном сечении x стержня rod_idx."""
        if not isinstance(rod_idx, int) or rod_idx < 0 or rod_idx >= self.n_rods:
            raise ValueError(f"Номер стержня должен быть от 1 до {self.n_rods}.")
        try:
            x = float(x)
        except (TypeError, ValueError):
            raise ValueError("Координата сечения x должна быть числом.")
        if not math.isfinite(x):
            raise ValueError("Координата сечения x должна быть конечным числом.")
        rod = self.rods[rod_idx]
        L = float(rod["L"])
        A = float(rod["A"])
        sigma_allow = float(rod["sigma"])
        if x < -1e-12 or x > L + 1e-12:
            raise ValueError(f"Локальная координата x должна находиться в пределах [0; {L:g}] м.")
        x_clamped = max(0.0, min(L, float(x)))
        u_val = self.eval_u(rod_idx, x_clamped, deltas)
        N_val = self.eval_N(rod_idx, x_clamped, deltas)
        sigma_val = N_val / A
        ratio = abs(sigma_val) / sigma_allow if sigma_allow > 0 else 0.0
        return {
            "rod_index": rod_idx,
            "x": x_clamped,
            "L": L,
            "u": u_val,
            "N": N_val,
            "sigma": sigma_val,
            "sigma_allow": sigma_allow,
            "utilization": ratio,
            "is_safe": abs(sigma_val) <= sigma_allow * (1.0 + 1e-12),
        }
