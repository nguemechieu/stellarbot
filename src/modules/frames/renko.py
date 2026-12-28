from PySide6 import QtWidgets
from PySide6.QtWidgets import QVBoxLayout, QHBoxLayout, QPushButton, QFileDialog, QMessageBox
import pandas as pd
from src.modules.frames.chart_canvas import MarketCanvas


def add_chart():
    """Simulate adding a new chart (placeholder functionality)."""
    print("Add Chart button clicked")


def remove_chart():
    """Simulate removing a chart (placeholder functionality)."""
    print("Remove Chart button clicked")


class Renko(QtWidgets.QWidget):
    """A PyQt5 widget for displaying a Renko chart using mplfinance."""

    def __init__(self, parent=None, controller=None, df=None):
        """Initialize the Renko chart widget."""
        super().__init__(parent)
        self.canvas = None
        self.fig = None
        self.controller = controller
        self.setGeometry(
            0, 0,1530,780
        )
        # Ensure the 'Date' column is in datetime format
        self.df = pd.DataFrame(df)
        if 'Date' not in self.df:
            self.df['Date'] = pd.Series(dtype='datetime64[ns]')
        self.df['Date'] = pd.to_datetime(self.df['Date'])
        self.df.set_index('Date', inplace=True)

        # Setup UI components
        self.setup_ui()

    def setup_ui(self):
        """Set up the UI with buttons and chart."""
        layout = QVBoxLayout(self)

        # Toolbar layout for buttons
        toolbar = QHBoxLayout()
        layout.addLayout(toolbar)

        # Add Chart Button
        add_chart_button: QPushButton | QPushButton = QPushButton("Add Chart", self)
        add_chart_button.clicked.connect(add_chart)
        toolbar.addWidget(add_chart_button)

        # Remove Chart Button
        remove_chart_button = QPushButton("Remove Chart", self)
        remove_chart_button.clicked.connect(remove_chart)
        toolbar.addWidget(remove_chart_button)

        # Refresh Button
        refresh_button = QPushButton("Refresh Data", self)
        refresh_button.clicked.connect(self.refresh_chart)
        toolbar.addWidget(refresh_button)

        # Save Button
        save_button = QPushButton("Save Chart", self)
        save_button.clicked.connect(self.save_chart)
        toolbar.addWidget(save_button)

        # Create the Renko chart
        self.create_renko_chart(layout)

    def create_renko_chart(self, layout):
        if self.canvas is None:
            self.canvas = MarketCanvas(self.df, "renko", self)
            layout.addWidget(self.canvas)
        else:
            self.canvas.set_frame(self.df)

    def refresh_chart(self):
        self.create_renko_chart(self.layout())

    def save_chart(self):
        if self.canvas:
            self.canvas.save_dialog()
