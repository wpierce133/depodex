"""grid.py - Line and grid forming classes.
"""
import importlib
import math
from dataclasses import dataclass, field
from statistics import mean
from typing import List, Literal, Optional, Tuple, Union

from pdfminer.layout import LTChar, LTCurve, LTRect, LTTextBox
import logging


logger = logging.getLogger(__name__)
logger.addHandler(logging.NullHandler())


@dataclass(frozen=True)
class LineGeom:
    """ Custom Line Class """
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def angle(self) -> float:
        """Angle of line in radians, normalized to (-π/2, π/2)."""
        raw_angle = math.atan2(self.y1 - self.y0, self.x1 - self.x0)
        return (raw_angle + math.pi / 2) % math.pi - math.pi / 2

    @property
    def length(self) -> float:
        """Length of line."""
        return math.sqrt((self.x1 - self.x0) ** 2 + (self.y1 - self.y0) ** 2)

    @property
    def orientation(self) -> Literal["horizontal", "vertical"]:
        """Determine if the lines are closer to horizontal or vertical."""
        return "horizontal" if abs(self.angle) < math.pi / 4 else "vertical"

    def rotate_to_nearest_quadrantal(self) -> 'LineGeom':
        """Rotated to the nearest quadrantal angle (0, pi/2, pi, 3pi/2)."""
        # Quadrantal angles in radians
        quadrantal_angles = [0, math.pi / 2, math.pi,
                             3 * math.pi / 2, 2 * math.pi]

        # Find the nearest quadrantal angle
        current_angle = self.angle
        nearest_angle = min(quadrantal_angles,
                            key=lambda a: abs(a - current_angle))

        # Compute new end points based on the nearest quadrantal angle
        cx, cy = (self.x0 + self.x1) / 2, (self.y0 + self.y1) / 2  # center
        half_length = self.length / 2

        # Calculate new end points based on the snapped angle
        dx = half_length * math.cos(nearest_angle)
        dy = half_length * math.sin(nearest_angle)

        x0_new, y0_new = cx - dx, cy - dy
        x1_new, y1_new = cx + dx, cy + dy

        return LineGeom(x0_new, y0_new, x1_new, y1_new)

    def get_center(self) -> Tuple[float, float]:
        """Returns the center point of the line."""
        return (self.x0 + self.x1) / 2, (self.y0 + self.y1) / 2

    def rotate_about_point(
            self,
            angle:
            float, pivot: Tuple[float, float]) -> 'LineGeom':
        """Rotate the line around a given pivot point."""
        cx, cy = pivot

        def rotate_point(x, y):
            dx, dy = x - cx, y - cy
            new_x = cx + (dx * math.cos(angle)) - (dy * math.sin(angle))
            new_y = cy + (dx * math.sin(angle)) + (dy * math.cos(angle))
            return new_x, new_y

        x0_new, y0_new = rotate_point(self.x0, self.y0)
        x1_new, y1_new = rotate_point(self.x1, self.y1)

        return LineGeom(x0_new, y0_new, x1_new, y1_new)

    def try_combined_extents(
            self,
            other: 'LineGeom',
            angle_tol: float = math.pi / 90
    ) -> Tuple['LineGeom', 'LineGeom']:
        """Extend two parallel lines to their maximum extents while maintaining 
        their independent spacing and original rotation.

        Ensures table reconstruction by keeping lines separate but extended.

        Args:
            other (LineGeom): Another parallel line to extend.
            angle_tol (float): Tolerance for considering angles equal.

        Returns:
            Tuple[LineGeom, LineGeom]: Two extended lines, preserving
                                        parallelism.
        """
        # If the angles are too different, return both lines as is
        if not self.is_congruent(other, angle_tol, ignore_length=True):
            return self, other

        # Store original centers before rotation
        center_self = self.get_center()
        center_other = other.get_center()

        # Rotate both lines to be horizontal or vertical
        self_p = self.rotate_about_point(-self.angle, center_self)
        other_p = other.rotate_about_point(-self.angle, center_other)

        if self.orientation == "horizontal":
            # Extend X bounds while keeping Y values independent
            min_x = min(self_p.x0, self_p.x1, other_p.x0, other_p.x1)
            max_x = max(self_p.x0, self_p.x1, other_p.x0, other_p.x1)

            # Preserve independent spacing by keeping each Y unchanged
            extended_self = LineGeom(min_x, self_p.y0, max_x, self_p.y1)
            extended_other = LineGeom(min_x, other_p.y0, max_x, other_p.y1)

        else:  # Vertical case
            # Extend Y bounds while keeping X values independent
            min_y = min(self_p.y0, self_p.y1, other_p.y0, other_p.y1)
            max_y = max(self_p.y0, self_p.y1, other_p.y0, other_p.y1)

            # Preserve independent spacing by keeping each X unchanged
            extended_self = LineGeom(self_p.x0, min_y, self_p.x1, max_y)
            extended_other = LineGeom(other_p.x0, min_y, other_p.x1, max_y)

        # Rotate both extended lines back to original angles using their
        # original centers
        rotated_self = extended_self.rotate_about_point(
            self.angle, center_self)
        rotated_other = extended_other.rotate_about_point(
            other.angle, center_other)

        return rotated_self, rotated_other

    def is_congruent(
            self,
            other: 'LineGeom',
            angle_tol=1e-3,
            length_tol=1e-3,
            ignore_length: bool = False) -> bool:
        """Check if line same length and angle as other line."""
        if ignore_length:
            return abs(self.angle - other.angle) < angle_tol

        return (
            abs(self.length - other.length) < length_tol
            and abs(self.angle - other.angle) < angle_tol
        )

    def is_same_row_col(
            self,
            other: 'LineGeom',
            angle_tol: float = 1e-3,
            length_tol: float = 1e-3,
            ignore_length: bool = False) -> bool:
        """Check if other line is part of the same row or column.

        First checks congruency. If congruent, rotates lines to the nearest
        quadrantal about their center to check if endpoints line up.

        Note: this assumes no skew is present.
        """
        if not self.is_congruent(other, angle_tol=angle_tol,
                                 length_tol=length_tol,
                                 ignore_length=ignore_length):
            print(f"self not congruent with other: {other}")
            return False

        r_s = self.rotate_to_nearest_quadrantal()
        r_o = other.rotate_to_nearest_quadrantal()

        if self.orientation == "horizontal":
            return abs(r_s.x0 - r_o.x0) < length_tol
        return abs(r_s.y0 - r_o.y0) < length_tol

    def is_perpendicular(self,
                         line: Optional['LineGeom'] = None,
                         angle: Optional[float] = 0,
                         angle_tol=1e-3) -> bool:
        """Check for perpendicularity.

        If line provided, then checks if line is perpendicular to self.
        Otherwise checks if angle is perpendicular to angle of self.

        Two lines are perpendicular if the difference between their angles
        is close to π/2 (90 degrees) or 3π/2 (270 degrees).
        """
        if line:
            angle_diff = abs(self.angle - line.angle) % math.pi
        elif angle is not None:
            angle_diff = abs(self.angle - angle) % math.pi
        else:
            raise ValueError("Line or an angle must be provided.")

        return abs(angle_diff - math.pi / 2) < angle_tol

    def __repr__(self):
        return f"<LineGeom ({self.x0},{self.y0}) -> ({self.x1},{self.y1})>"


@dataclass(frozen=True)
class RectGeom:
    x0: float
    y0: float
    x1: float
    y1: float

    @classmethod
    def from_sixminer(
        cls,
        obj: Union[LTRect, LTCurve, LTTextBox, LTChar]
    ) -> 'RectGeom':
        """Create rectangle for sixminer shape or text.

        LTCurves are assumed as bounding box corners.
        """
        if isinstance(obj, (LTRect, LTTextBox, LTChar)):
            return cls(obj.x0, obj.y0, obj.x1, obj.y1)
        elif isinstance(obj, LTCurve):
            # Curves can be complex, so we approximate with its bounding box.
            return cls(obj.bbox[0], obj.bbox[1], obj.bbox[2], obj.bbox[3])
        else:
            raise TypeError(f"Unsupported type: {type(obj)}")

    def explode(self) -> Tuple[LineGeom, LineGeom, LineGeom, LineGeom]:
        """Explode the rectangle into 4 lines."""
        return (
            LineGeom(self.x0, self.y0, self.x1, self.y0),  # Bottom edge
            LineGeom(self.x1, self.y0, self.x1, self.y1),  # Right edge
            LineGeom(self.x0, self.y1, self.x1, self.y1),  # Top edge
            LineGeom(self.x0, self.y0, self.x0, self.y1),  # Left edge
        )

    def contains(
        self,
        other: Union['RectGeom', LTRect, LTCurve, LTTextBox, LTChar]
    ) -> bool:
        """Check if geometry contains the other."""
        if isinstance(other, (LTRect, LTCurve, LTTextBox, LTChar)):
            other = RectGeom.from_sixminer(other)

        return (self.x0 <= other.x0 and self.y0 <= other.y0 and
                self.x1 >= other.x1 and self.y1 >= other.y1)

    def __repr__(self):
        return f"<RectGeom: ({self.x0}, {self.y0}) -> ({self.x1}, {self.y1})>"


@dataclass
class TableLines:
    """A list of congruent lines (same length, angle) """
    rows: List[LineGeom] = field(default_factory=list)
    columns: List[LineGeom] = field(default_factory=list)

    @property
    def angle(self) -> float:
        """Normalized table rotation (assumes upright table)."""
        if self.rows:
            return mean(ln.angle for ln in self.rows)
        if self.columns:
            return mean(ln.angle for ln in self.columns) - math.pi / 2
        raise ValueError("Cannot compute angle with no rows or columns.")

    @property
    def is_table_defined(self) -> bool:
        """ Check if table defined.
        Must have two row lines and two col lines to form most
        simple 1 row x 1 column (single cell) table.
        """
        return len(self.rows) >= 2 and len(self.columns) >= 2

    def groupby_proximity(self, distance_threshold=20) -> List['TableLines']:
        """
        Groups table lines into separate tables based on proximity.

        Uses Agglomerative Clustering to determine clusters.

        Args:
            distance_threshold: Maximum distance between line centers to be
                                considered part of the same table.

        Returns:
            A list of `TableLines` objects representing separate tables.
        """
        try:
            # Lazy load numpy
            np = importlib.import_module("numpy")
        except ImportError:
            logger.error(
                "Missing dependency: 'numpy' is required for clustering. "
                "Install it using: pip install 'docugrid[ocr]'"
            )
            return [self]

        try:
            # Lazy load AgglomerativeClustering
            sklearn_cluster = importlib.import_module("sklearn.cluster")
            AgglomerativeClustering = getattr(sklearn_cluster,
                                              "AgglomerativeClustering")
        except ImportError:
            logger.error(
                "Missing dependency: 'scikit-learn' is required for "
                "clustering. Install it using: pip install 'docugrid[ocr]'"
            )
            return [self]

        # Combine both row and column lines
        all_lines = self.rows + self.columns

        if not all_lines:
            logger.error("No lines provided. Returning single group.")
            return [self]  # Return as single table if clustering not possible

        # Extract center points of all lines
        centers = np.array([line.get_center() for line in all_lines])

        # Apply Agglomerative Clustering
        clustering = AgglomerativeClustering(
            n_clusters=None,  # Auto-detect clusters
            distance_threshold=distance_threshold,
            linkage="single"
        ).fit(centers)

        labels = clustering.labels_

        # Organize clustered lines into separate TableLines instances
        clusters = {}
        for line, label in zip(all_lines, labels):
            if label not in clusters:
                clusters[label] = TableLines()
            if line in self.rows:
                clusters[label].rows.append(line)
            else:
                clusters[label].columns.append(line)

        return list(clusters.values())

    def try_append(
            self,
            line: LineGeom,
            angle_tol: float = 1e-3,
            length_tol: float = 1e-3,
            ignore_length: bool = False,
            extend_lines: bool = False) -> Optional[LineGeom]:
        """ Try to append line to the table.

        If table is empty, line is added to rows or columns.

        Otherwise, line is checked if consistent with row or column,
        and appended consistently to rows list or columns list.

        If no match, the original line is returned.

        Args:
            line: other line geometry.
            angle_tol: congruity angle tolerance.
            length_tol: length tolerance.
            ignore_length: set True to only check for angle tolerance.
                defaults to False.
            extend_lines: set True to extend self/other to the maximum length
                of self and other. defaults to False.
        """
        def _set_row():
            if extend_lines:
                ln1, ln2 = self.rows[-1].try_combined_extents(line)
                self.rows[-1] = ln1
                self.rows.append(ln2)
            else:
                self.rows.append(line)

        def _set_column():
            if extend_lines:
                ln1, ln2 = self.columns[-1].try_combined_extents(line)
                self.columns[-1] = ln1
                self.columns.append(ln2)
            else:
                self.columns.append(line)
            self.columns.append(line)

        # Empty table, attempt to start new table.
        if len(self.rows) == 0 and len(self.columns) == 0:
            if line.orientation == "horizontal":
                self.rows.append(line)
                return
            else:
                self.columns.append(line)
                return

        # Case of pre-existing row and no column
        elif len(self.rows) > 0 and len(self.columns) == 0:
            if line.orientation == "horizontal":
                if self.rows[-1].is_same_row_col(
                        line, angle_tol, length_tol, ignore_length):
                    _set_row()
                    return
            elif line.is_perpendicular(angle=-math.pi/2, angle_tol=angle_tol):
                self.columns.append(line)
                return

        # Case of pre-existing column and no row
        elif len(self.rows) == 0 and len(self.columns) > 0:
            if line.orientation == "vertical":
                if self.columns[-1].is_same_row_col(
                        line, angle_tol, length_tol, ignore_length):
                    _set_column()
            elif line.is_perpendicular(angle=-math.pi/2, angle_tol=angle_tol):
                self.rows.append(line)
                return

        else:
            if line.orientation == "horizontal":
                if self.rows[-1].is_same_row_col(
                        line, angle_tol, length_tol, ignore_length):
                    _set_row()
                    return
            elif self.columns[-1].is_same_row_col(
                    line, angle_tol, length_tol, ignore_length):
                _set_column()
                return

        # return line if no match
        return line
