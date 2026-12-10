"""Online speaker clustering of live segments from their voice embeddings."""

from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np
from numpy.typing import NDArray

# Cosine similarity above which a voice joins the closest known speaker.
SAME_SPEAKER_SIMILARITY = 0.35
SPEAKER_LABEL_FORMAT = "SPEAKER_{:02d}"

Vector = NDArray[np.float64]


def unit(vector: Vector) -> Optional[Vector]:
    """
    Scale a vector to length 1

    Args:
        vector (Vector): embedding
    Returns:
        Optional[Vector]: unit vector, None when the norm is zero or not finite
    """
    norm = float(np.linalg.norm(vector))
    if norm == 0.0 or not np.isfinite(norm):
        return None
    return vector / norm


@dataclass
class OnlineSpeakers:
    """Assign each embedding to the closest speaker centroid, or open a new speaker."""

    threshold: float = SAME_SPEAKER_SIMILARITY
    first_index: int = 0
    centroids: List[Vector] = field(default_factory=list)
    counts: List[int] = field(default_factory=list)

    def label(self, index: int) -> str:
        """
        Get the label of a speaker

        Args:
            index (int): position in the centroid list
        Returns:
            str: "SPEAKER_NN"
        """
        return SPEAKER_LABEL_FORMAT.format(self.first_index + index)

    def assign(self, embedding: Vector) -> Optional[str]:
        """
        Find or create the speaker of a voice embedding and update its centroid

        Args:
            embedding (Vector): voice embedding of one segment
        Returns:
            Optional[str]: speaker label, None when the embedding is unusable
        """
        vector = unit(np.asarray(embedding, dtype=np.float64).ravel())
        if vector is None:
            return None
        if self.centroids:
            similarities = [float(np.dot(vector, centroid)) for centroid in self.centroids]
            best = int(np.argmax(similarities))
            if similarities[best] >= self.threshold:
                return self.join(best, vector)
        self.centroids.append(vector)
        self.counts.append(1)
        return self.label(len(self.centroids) - 1)

    def join(self, index: int, vector: Vector) -> str:
        """
        Add a voice to a known speaker (running mean, renormalized)

        Args:
            index (int): speaker position
            vector (Vector): unit embedding
        Returns:
            str: speaker label
        """
        count = self.counts[index]
        mean = (self.centroids[index] * count + vector) / (count + 1)
        centroid = unit(mean)
        self.centroids[index] = centroid if centroid is not None else vector
        self.counts[index] = count + 1
        return self.label(index)
