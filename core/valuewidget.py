"""
/***************************************************************************
         Value Tool       - A QGIS plugin to get values at the mouse pointer
                             -------------------
    begin                : 2008-08-26
    copyright            : (C) 2008 by G. Picard
    email                : 
 ***************************************************************************/

/***************************************************************************
 *                                                                         *
 *   This program is free software; you can redistribute it and/or modify  *
 *   it under the terms of the GNU General Public License as published by  *
 *   the Free Software Foundation; either version 2 of the License, or     *
 *   (at your option) any later version.                                   *
 *                                                                         *
 ***************************************************************************/
 This script initializes the plugin, making it known to QGIS.
"""
from __future__ import print_function
from builtins import str
from builtins import range

import logging
# use logging.DEBUG for linux debug
# change the level back to logging.WARNING(the default) before releasing
logging.basicConfig(level=logging.WARNING)

from qgis.PyQt import QtCore, QtGui
from qgis.PyQt.QtCore import *
from qgis.PyQt.QtGui import *
from qgis.PyQt.QtWidgets import *
from qgis.core import *

from .ui_valuewidgetbase import Ui_ValueWidgetBase as Ui_Widget
import traceback
import math

hasqwt=True
try:
    from PyQt.Qwt5 import QwtPlot,QwtPlotCurve,QwtScaleDiv,QwtSymbol
except:
    hasqwt=False

#test if matplotlib >= 1.0
hasmpl=True
try:
    import matplotlib
    import matplotlib.pyplot as plt 
    import matplotlib.ticker as ticker
    from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg
except:
    hasmpl=False
if hasmpl:
    if int(matplotlib.__version__[0]) < 1:
        hasmpl = False

debug=0

class ValueWidget(QWidget, Ui_Widget):

    def __init__(self, iface):

        self.hasqwt=hasqwt
        self.hasmpl=hasmpl
        self.layerMap=dict()
        self.statsChecked=False
        self.ymin=0
        self.ymax=250
        self.isActive=False

        # Statistics (>=1.9)
        self.statsSampleSize = 2500000
        self.stats = {} # stats per layer

        self.layersSelected=[]
        self.layerBands=dict()

        self.iface=iface
        self.canvas=self.iface.mapCanvas()
        self.updateLayersAll() #self.iface.legendInterface()
        self.logger = logging.getLogger('.'.join((__name__, 
                                        self.__class__.__name__)))

        QWidget.__init__(self)
        self.setupUi(self)
        self.tabWidget.setEnabled(False)
        self.btnSaveSettings.setVisible(False) # btn to save settings no necessary, settings are saved on unloading
        self.loadSettings()

        #self.setupUi_plot()
        #don't setup plot until Plot tab is clicked - workaround for bug #7450
        #qgis will still crash in some cases, but at least the tool can be used in Table mode
        self.qwtPlot = None
        self.mplPlot = None
        self.mplLine = None
        self.meshDS = None #mesh Dataset
        self.actDSGrp = None #mesh active Dataset Group
        self.dsInd = None #mesh active Dataset in Group
        self.meshGrpDS = {} #dictionary={meshLayerID: [activeGroup, activeDataset]}

        self.plotSelector.currentIndexChanged .connect(self.changePlot)
        self.tabWidget.currentChanged .connect(self.tabWidgetChanged)
        self.cbxLayers.currentIndexChanged .connect(self.updateLayers)
        self.cbxBands.currentIndexChanged .connect(self.updateLayers)
        self.tableWidget2.cellChanged .connect(self.layerSelected)

    def loadSettings(self):
        self.cbxClick.setChecked( QSettings().value('plugins/valuetool/mouseClick', False, type=bool ) )
        cbxEnable = QSettings().value('plugins/valuetool/cbxEnable', True, type=bool ) 
        self.cbxEnable.setChecked( cbxEnable )
        self.cbxEnable.setChecked( False )
        self.changeActive(cbxEnable)

        self.cbxDigits.setChecked(QSettings().value('plugins/valuetool/cbxDigits', False, type=bool ) )
        self.spinDigits.setValue(QSettings().value('plugins/valuetool/spinDigits', 2, type=int ) )
        self.tableWidget.setColumnWidth(0, 150 ) # first column 'Layer'
        self.tableWidget.setColumnWidth(1, 80 ) # second column 'value'
        self.tableWidget.setColumnWidth(2, 50 ) # third column 'row'          
        self.tableWidget.setColumnWidth(3, 50 ) # fourth column 'column'

    def setupUi_plot(self):
        try:
            # plot
            self.plotSelector.setVisible( False )
            self.cbxStats.setVisible( False )
            # stats by default because estimated are fast
            self.cbxStats.setChecked( True )
            self.plotSelector.addItem( 'Qwt' )
            self.plotSelector.addItem( 'mpl' )

            # Page 2 - qwt
            if self.hasqwt:
                self.qwtPlot = QwtPlot(self.stackedWidget)
                self.qwtPlot.setAutoFillBackground(False)
                self.qwtPlot.setObjectName("qwtPlot")
                self.curve = QwtPlotCurve()
                self.curve.setSymbol(
                    QwtSymbol(QwtSymbol.Ellipse,
                              QBrush(Qt.GlobalColor.white),
                              QPen(Qt.GlobalColor.red, 2),
                              QSize(9, 9)))
                self.curve.attach(self.qwtPlot)
            else:
                self.qwtPlot = QLabel("Need Qwt >= 5.0 or matplotlib >= 1.0 !")

            sizePolicy = QSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
            sizePolicy.setHorizontalStretch(0)
            sizePolicy.setVerticalStretch(0)
            sizePolicy.setHeightForWidth(self.qwtPlot.sizePolicy().hasHeightForWidth())
            self.qwtPlot.setSizePolicy(sizePolicy)
            self.qwtPlot.updateGeometry()
            self.stackedWidget.addWidget(self.qwtPlot)

            #Page 3 - matplotlib
            self.mplLine = None #make sure to invalidate when layers change
            if self.hasmpl:
                # mpl stuff
                # should make figure light gray
                self.mplBackground = None #http://www.scipy.org/Cookbook/Matplotlib/Animations
                self.mplFig = plt.Figure(facecolor='w', edgecolor='w')
                self.mplFig.subplots_adjust(left=0.1, right=0.975, bottom=0.13, top=0.95)
                self.mplPlt = self.mplFig.add_subplot(111)   
                self.mplPlt.tick_params(axis='both', which='major', labelsize=12)
                self.mplPlt.tick_params(axis='both', which='minor', labelsize=10)                           
                # qt stuff
                self.pltCanvas = FigureCanvasQTAgg(self.mplFig)
                self.pltCanvas.setParent(self.stackedWidget)
                self.pltCanvas.setAutoFillBackground(False)
                self.pltCanvas.setObjectName("mplPlot")
                self.mplPlot = self.pltCanvas
            else:
                self.mplPlot = QLabel("Need Qwt >= 5.0 or matplotlib >= 1.0 !")

            sizePolicy = QSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
            sizePolicy.setHorizontalStretch(0)
            sizePolicy.setVerticalStretch(0)
            sizePolicy.setHeightForWidth(self.mplPlot.sizePolicy().hasHeightForWidth())
            self.mplPlot.setSizePolicy(sizePolicy)
            self.mplPlot.updateGeometry()
            self.stackedWidget.addWidget(self.mplPlot)

            if (self.hasqwt and self.hasmpl):
                self.plotSelector.setEnabled(True)
                self.plotSelector.setVisible(True)
                self.plotSelector.setCurrentIndex(0);
            else:
                if self.hasqwt:
                    self.plotSelector.setCurrentIndex(0);
                else:
                    self.plotSelector.setCurrentIndex(1);
            self.changePlot()
        except Exception as e:
            gotErr = [u'Error setupUi_plot: {}'.format(type(e).__name__), Qgis.Warning]
            QgsMessageLog.logMessage(traceback.format_exc(), 'valuetool', Qgis.Critical)

    def keyPressEvent( self, e ):
      if ( e.modifiers() == Qt.KeyboardModifier.ControlModifier or e.modifiers() == Qt.KeyboardModifier.MetaModifier ) and e.key() == Qt.Key.Key_C:
        items = ''
        for rec in range( self.tableWidget.rowCount() ):
          items += '"' + self.tableWidget.item( rec, 0 ).text() + '",' + self.tableWidget.item( rec, 1 ).text() + "\n"
        if not items == '':
          clipboard = QApplication.clipboard()
          clipboard.setText( items )
      else:
        QWidget.keyPressEvent( self, e )

    def changePlot(self):
        if (self.plotSelector.currentText()=='mpl'):
            self.stackedWidget.setCurrentIndex(1)
        else:
            self.stackedWidget.setCurrentIndex(0)

    def changeActive(self,active,gui=True):
        self.isActive=active
        
        if (active):
            self.cbxEnable.setCheckState(Qt.CheckState.Checked)
            self.canvas.layersChanged .connect(self.invalidatePlot)
            if not self.cbxClick.isChecked():
                self.canvas.xyCoordinates.connect(self.printValue)
        else:
            self.cbxEnable.setCheckState(Qt.CheckState.Unchecked)
            try:
                self.canvas.layersChanged.disconnect(self.invalidatePlot)
                self.canvas.xyCoordinates.disconnect(self.printValue)
            except (TypeError, RuntimeError):
                pass

        if gui:
            self.tabWidget.setEnabled(active)
            if active:
                self.labelStatus.setText(self.tr("Value tool is enabled"))
                if self.tabWidget.currentIndex()==2:
                    self.updateLayers()
            else:
                self.labelStatus.setText(self.tr(""))
                #use this to clear plot when deactivated
                #self.values=[]
                #self.showValues()

    def activeRasterLayers(self, index=None):
        layers=[]
        allLayers=[]
        self.meshGrpDS={}

        if not index: 
            index=self.cbxLayers.currentIndex()
        if index == 0: #visible layers
            allLayers=self.canvas.layers()            
        elif index == 1: #all layers
            allLayers=self.legend
        elif index == 2:
            for layer in self.legend:
                if layer.id() in self.layersSelected:
                    allLayers.append(layer)

        for layer in allLayers:
            if (layer is not None and layer.isValid()
                    and layer.providerType() in ("gdal", "postgresraster", "datacube_viewer")
                    and layer.dataProvider()
                    and (layer.dataProvider().capabilities() & QgsRasterDataProvider.IdentifyValue)
                    and (layer.dataProvider().xSize() and layer.dataProvider().ySize())):
                layers.append(layer)
            if layer.type() == QgsMapLayer.MeshLayer:
                layer.createMapRenderer(QgsRenderContext())
                self.actDSGrp = layer.rendererSettings().activeScalarDatasetGroup()
                self.dsInd = self.currentDatasetsForDatasetGroup(layer,self.actDSGrp)[0]
                self.meshGrpDS[layer.id()]=[self.actDSGrp, self.dsInd]
                self.meshDS = QgsMeshDatasetIndex(self.actDSGrp, self.dsInd)
                layers.append(layer)

        return layers

    def countBands(self, layer):
        if layer.type() == QgsMapLayer.RasterLayer:
            resp = layer.bandCount()
        elif layer.type() == QgsMapLayer.MeshLayer:
            resp = layer.dataProvider().datasetGroupCount()
        else:
            resp=0
        return resp
    
    def getValue(self, layer, pos, bands):
        if layer.type() == QgsMapLayer.RasterLayer:
            ident = {}
            for band in bands:
                bandvalue = layer.dataProvider().sample(pos, band)[0]
                ident[band] = "no data" if math.isnan(bandvalue) else bandvalue
        elif layer.type() == QgsMapLayer.MeshLayer:
            try:                    
                ident = {1:layer.datasetValue(self.meshDS, pos).scalar()}
            except:
                ident = {1:None}
        else:
            ident = None
        return ident
    
    def getRowCol(self, layer, pos):
        # get row and column indices of a RasterLayer
        # indices are zero based
        rowCol={}
        if layer.type() == QgsMapLayer.RasterLayer:
            extent = layer.dataProvider().extent()
            xres = extent.width() / layer.dataProvider().xSize()
            yres = extent.height() / layer.dataProvider().ySize()
            
            rowCol["row"] = int(math.floor((extent.yMaximum() - pos.y()) / yres))
            rowCol["col"] = int(math.floor((pos.x() - extent.xMinimum()) / xres))
        else:
            rowCol["row"] = ""
            rowCol["col"] = ""
        return rowCol
    
    def activeBandsForRaster(self,layer):
        activeBands=[]
        if layer.type()==QgsMapLayer.RasterLayer:
            if self.cbxBands.currentIndex() == 1 and layer.renderer():
                activeBands = layer.renderer().usesBands()                 
            elif self.cbxBands.currentIndex() == 2:
                if layer.bandCount()==1:
                    activeBands=[1]
                else:
                    activeBands = self.layerBands[layer.id()] if (layer.id() in self.layerBands) else []
            else:
                activeBands = list(range(1,layer.bandCount()+1))
        elif layer.type()==QgsMapLayer.MeshLayer:
            activeBands = [1] #list(range(1,layer.dataProvider().datasetGroupCount()+1))
        
        return activeBands

    def printValue(self,position):        
        if debug > 0:
            print(position)

        if not position:
            return
        if self.tabWidget.currentIndex()==2:
            return

        if debug > 0:
            print("%d active rasters, %d canvas layers" %(len(self.activeRasterLayers()),self.canvas.layerCount()))
        try:
            layers = self.activeRasterLayers()
        except Exception as e:
            gotErr = [u'Error on activeRasterLayers(): {}'.format(type(e).__name__), Qgis.Warning]
            QgsMessageLog.logMessage(traceback.format_exc(), 'valuetool', Qgis.Critical)
            self.updateLayers()
            return
        
        if len(layers) == 0:
            if self.canvas.layerCount() > 0:
                self.labelStatus.setText(self.tr("No valid layers to display - change layers in options"))
            else:
                self.labelStatus.setText(self.tr("No valid layers to display"))
            self.values=[]         
            self.showValues()
            return
        
        numFormat = str("{:."+str(self.spinDigits.value())+"f}") #28 issue from jjimenezshaw request
        strFmt = '\''+numFormat+ ','+numFormat+'\''
        self.labelStatus.setText(self.tr('Coordinate:') + strFmt.format(position.x(), position.y()))

        needextremum = (self.tabWidget.currentIndex()==1) # if plot is shown

        # count the number of requires rows and remember the raster layers
        nrow=0
        rasterlayers=[]
        layersWOStatistics=[]

        for layer in layers:
            if layer.type() == QgsMapLayer.RasterLayer:
                nrow+=layer.bandCount()
                rasterlayers.append(layer)

                # check statistics for each band
                if needextremum:
                    for i in range( 1,layer.bandCount()+1 ):
                        has_stats = self.getStats ( layer, i ) is not None
                        if not layer.id() in self.layerMap and not has_stats\
                                and not layer in layersWOStatistics:
                            layersWOStatistics.append(layer)
            if layer.type() == QgsMapLayer.MeshLayer:
                rasterlayers.append(layer)

        if layer.type() == QgsMapLayer.RasterLayer and layersWOStatistics and not self.statsChecked:
          self.calculateStatistics(layersWOStatistics)
                  
        irow=0
        self.values=[]
        self.ymin=1e38
        self.ymax=-1e38

        mapCanvasSrs = self.iface.mapCanvas().mapSettings().destinationCrs() #era self.iface.mapCanvas().mapRenderer().destinationCrs()

        # TODO - calculate the min/max values only once, instead of every time!!!
        # keep them in a dict() with key=layer.id()
               
        for layer in rasterlayers:
            layername=str(layer.name())
            layerSrs = layer.crs()

            pos = position         

            # if given no position, get dummy values
            if position is None:
                pos = QgsPoint(0,0)
            # transform points if needed
            elif not mapCanvasSrs == layerSrs: #Almerio: and self.iface.mapCanvas().hasCrsTransformEnabled(): 
              srsTransform = QgsCoordinateTransform(mapCanvasSrs, layerSrs, QgsProject.instance())
              try:
                pos = srsTransform.transform(position)
              except QgsCsException as err:
                # ignore transformation errors
                continue

            if True: # for QGIS >= 1.9
              if not layer.dataProvider():
                continue
              
              totalBands = self.countBands(layer)
              activeBands = self.activeBandsForRaster(layer)
              ident = None
              if position is not None:
                canvas = self.iface.mapCanvas()

                # first test if point is within map layer extent 
                # maintain same behaviour as in 1.8 and print out of extent
                if not layer.dataProvider().extent().contains( pos ):
                  ident = {iband:str(self.tr('out of extent')) for iband in activeBands}
                  rowCol = {"row":"","col":""}
                  
                # we can only use context if layer is not projected
                elif layer.dataProvider().crs() != canvas.mapSettings().destinationCrs(): #Almerio: tinha no inicio: "canvas.hasCrsTransformEnabled() and " but it is always enabled
                  ident = self.getValue(layer, pos, activeBands)
                  rowCol = self.getRowCol(layer, pos)
                  
                else:
                  extent = canvas.extent()
                  width = round(extent.width() / canvas.mapUnitsPerPixel())
                  height = round(extent.height() / canvas.mapUnitsPerPixel())

                  extent = canvas.mapSettings().mapToLayerCoordinates( layer, extent )

                  ident = self.getValue(layer, pos, activeBands)
                  rowCol = self.getRowCol(layer, pos)
                
                if not len( ident ) > 0:
                    continue

              # if given no position, set values to 0
              if position is None and ident is not None and iter(ident.keys()) is not None:
                  rowCol = {"row":"","col":""}
                  
                  for key in ident.keys():
                      ident[key] = layer.dataProvider().noDataValue(key)

              # bands displayed depends on cbxBands (all / active / selected)
              for iband in activeBands: # loop over the active bands
                layernamewithband=layername
                if layer.type() == QgsMapLayer.MeshLayer:
                    grpDS = self.meshGrpDS[layer.id()]
                    layernamewithband+=' '+'[{},{}]'.format(grpDS[0],grpDS[1])
                if totalBands > 1:
                    if layer.type() == QgsMapLayer.RasterLayer:
                        layernamewithband+=' '+layer.bandName(iband)
                if not ident or iband not in ident: # should not happen
                  bandvalue = "?"
                else:
                  bandvalue = ident[iband]
                
                self.values.append((layernamewithband, str(bandvalue), str(rowCol["row"]), str(rowCol["col"])))                
                
                # mwindowshz Pull Request
                numFormat = str("{:."+str(self.spinDigits.value())+"f}") #28 issue from jjimenezshaw request                
                # jjimenezshaw solution when bandvalue not numeric
                if isinstance(bandvalue, (int, float)):                    
                    strFmt = '\''+numFormat+ ','+numFormat+','+ numFormat+'\''
                else:
                    strFmt = '\''+numFormat+ ','+numFormat+',{}\''                
                self.labelStatus.setText(self.tr('Coordinate:') + strFmt.format(position.x(), position.y(),bandvalue))
                
                if needextremum:
                  # estimated statistics
                  stats = self.getStats ( layer, iband )
                  if stats:
                    self.ymin=min(self.ymin,stats.minimumValue)
                    self.ymax=max(self.ymax,stats.maximumValue)

        if len(self.values) == 0:
            self.labelStatus.setText(self.tr("No valid bands to display"))

        self.showValues()

    def showValues(self):
        if self.tabWidget.currentIndex()==1:
            #TODO don't plot if there is no data to plot...
            try:
                self.plot()
            except Exception as e:
                gotErr = [u'Error on plot function: {}'.format(type(e).__name__), Qgis.Warning]
                QgsMessageLog.logMessage(traceback.format_exc(), 'valuetool', Qgis.Critical)
                self.updateLayers()            
        else:
            self.printInTable()

    def calculateStatistics(self,layersWOStatistics):
        
        self.invalidatePlot(False)

        self.statsChecked = True

        layerNames = []
        for layer in layersWOStatistics:
            if not layer.id() in self.layerMap:
                layerNames.append(layer.name())

        if ( len(layerNames) != 0 ):
            if not self.cbxStats.isChecked():
                for layer in layersWOStatistics:
                    self.layerMap[layer.id()] = True
                return
        else:
            print('ERROR, no layers to get stats for')
        
        save_state=self.isActive
        self.changeActive(False, False) # deactivate

        # calculate statistics
        for layer in layersWOStatistics:
            if not layer.id() in self.layerMap:
                self.layerMap[layer.id()] = True
                for i in range( 1,layer.bandCount()+1 ):
                    self.getStats ( layer, i , True )

        if save_state:
            self.changeActive(True, False) # activate if necessary

    # get cached statistics for layer and band or None if not calculated
    def getStats ( self, layer, bandNo, force = False ):
      if layer in self.stats:
        if bandNo in self.stats[layer] : 
          return self.stats[layer][bandNo]
      else:
        self.stats[layer] = {}
      
      if layer.type() == QgsMapLayer.RasterLayer:
          if force or layer.dataProvider().hasStatistics( bandNo, QgsRasterBandStats.Min | QgsRasterBandStats.Min, QgsRectangle(), self.statsSampleSize ):
            self.stats[layer][bandNo] = layer.dataProvider().bandStatistics( bandNo, QgsRasterBandStats.Min | QgsRasterBandStats.Min, QgsRectangle(), self.statsSampleSize )
            return self.stats[layer][bandNo]

      return None

    def printInTable(self):

        # set table widget row count
        self.tableWidget.setRowCount(len(self.values))

        irow=0
        for row in self.values:
          layername, value, idx_row, idx_column = row

          # limit number of decimal places if requested
          if self.cbxDigits.isChecked():
              try:
                  value = str("{0:."+str(self.spinDigits.value())+"f}").format(float(value))
              except ValueError:
                  pass

          if (self.tableWidget.item(irow,0)==None):
              # create the item
              self.tableWidget.setItem(irow,0,QTableWidgetItem())
              self.tableWidget.setItem(irow,1,QTableWidgetItem())
              self.tableWidget.setItem(irow,2,QTableWidgetItem())
              self.tableWidget.setItem(irow,3,QTableWidgetItem())

          self.tableWidget.item(irow,0).setText(layername)
          self.tableWidget.item(irow,1).setText(value)
          self.tableWidget.item(irow,2).setText(idx_row)
          self.tableWidget.item(irow,3).setText(idx_column)
          irow+=1


    def plot(self):
        numvalues=[]
        if ( self.hasqwt or self.hasmpl ):
            for row in self.values:
                layername, value, *_ = row
                try:
                    numvalues.append(float(value))
                except:
                    numvalues.append(0)

        ymin = self.ymin
        ymax = self.ymax
        if self.leYMin.text() != '' and self.leYMax.text() != '': 
            ymin = float(self.leYMin.text())
            ymax = float(self.leYMax.text())        

        if ( self.hasqwt and (self.plotSelector.currentText()=='Qwt') ):

            self.qwtPlot.setAxisMaxMinor(QwtPlot.xBottom,0)
            #self.qwtPlot.setAxisMaxMajor(QwtPlot.xBottom,0)
            self.qwtPlot.setAxisScale(QwtPlot.xBottom,1,len(self.values))
            #self.qwtPlot.setAxisScale(QwtPlot.yLeft,self.ymin,self.ymax)
            self.qwtPlot.setAxisScale(QwtPlot.yLeft,ymin,ymax)
            
            self.curve.setData(list(range(1,len(numvalues)+1)), numvalues)
            self.qwtPlot.replot()
            self.qwtPlot.setVisible(len(numvalues)>0)

        elif ( self.hasmpl and (self.plotSelector.currentText()=='mpl') ):

            self.mplPlt.clear()
            self.mplPlt.plot(list(range(1,len(numvalues)+1)), numvalues, marker='o', color='k', mfc='b', mec='b')
            self.mplPlt.xaxis.set_major_locator(ticker.MaxNLocator(integer=True))
            self.mplPlt.yaxis.set_minor_locator(ticker.AutoMinorLocator())
            self.mplPlt.set_xlim( (1-0.25,len(self.values)+0.25 ) )
            self.mplPlt.set_ylim( (ymin, ymax) ) 
            self.mplFig.canvas.draw()

    def invalidatePlot(self,replot=True):
        #if self.tabWidget.currentIndex()==2:
        self.updateLayers()        
        if not self.isActive:
            return
        self.statsChecked = False
        if self.mplLine is not None:
            del self.mplLine
            self.mplLine = None
        #update empty plot
        if replot and self.tabWidget.currentIndex()==1:
            #self.values=[]
            self.printValue( None )

    def resizeEvent(self, event):
        self.invalidatePlot()

    def tabWidgetChanged(self):
        #self.tabWidgetPage2.setVisible(False)
        try:
            self.updateLayers()
            if self.tabWidget.currentIndex()==1 and not self.qwtPlot:
                self.setupUi_plot()
        except Exception as e:
            gotErr = [u'Error tabWidgetChanged: {}'.format(type(e).__name__), Qgis.Warning]
            QgsMessageLog.logMessage(traceback.format_exc(), 'valuetool', Qgis.Critical)
        #if self.tabWidget.currentIndex()==2:
        #    self.updateLayers()
    
    # update list of All project layers
    def updateLayersAll(self):
        self.legend= list(QgsProject.instance().mapLayers().values())
    
    # update active layers in table
    def updateLayers(self):
        self.updateLayersAll()
        if self.tabWidget.currentIndex()!=2:
            return

        if self.cbxLayers.currentIndex() == 0:
            layers = self.activeRasterLayers(0)
        else:
            layers = self.activeRasterLayers(1)

        self.tableWidget2.blockSignals(True)
        self.tableWidget2.clearContents()
        self.tableWidget2.setRowCount(len(layers))
        self.tableWidget2.horizontalHeader().resizeSection(0, 20)
        self.tableWidget2.horizontalHeader().resizeSection(2, 20)

        j=0
        for layer in layers:
            item = QTableWidgetItem()
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            if self.cbxLayers.currentIndex() != 2:
                item.setFlags(item.flags() &~ Qt.ItemFlag.ItemIsEnabled)
                item.setCheckState(Qt.CheckState.Checked)
            else:
                if layer.id() in self.layersSelected:
                    item.setCheckState(Qt.CheckState.Checked)
                else:
                    item.setCheckState(Qt.CheckState.Unchecked)
            self.tableWidget2.setItem(j, 0, item)
            item = QTableWidgetItem(layer.name())
            item.setData(Qt.ItemDataRole.UserRole, layer.id())
            self.tableWidget2.setItem(j, 1, item)
            activeBands = self.activeBandsForRaster(layer) 
            button = QToolButton()
            button.setText("#") # TODO add edit? icon
            button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            group=QActionGroup(button)
            group.setExclusive( False )
            group.triggered.connect(self.bandSelected)
            if layer.type() == QgsMapLayer.RasterLayer and self.cbxBands.currentIndex()==2 and self.countBands(layer)>1:
                menu=QMenu()
                menu.installEventFilter(self)

                for iband in range(1,layer.bandCount()+1):
                    action = QAction(str(layer.bandName(iband)),group)
                    action.setData([layer.id(),iband,j,False])
                    action.setCheckable(True)
                    action.setChecked(iband in activeBands)
                    menu.addAction(action)
                if layer.bandCount() > 1:
                    action = QAction(str(self.tr("All")),group)
                    action.setData([layer.id(),-1,j,True])
                    action.setCheckable(False)
                    menu.addAction(action)
                    action = QAction(str(self.tr("None")),group)
                    action.setData([layer.id(),-1,j,False])
                    action.setCheckable(False)
                    menu.addAction(action)

                button.setMenu(menu)
            else:
                button.setEnabled(False)
            self.tableWidget2.setCellWidget(j, 2, button)
            item = QTableWidgetItem(str(activeBands))
            item.setToolTip(str(activeBands))
            self.tableWidget2.setItem(j, 3, item)
            j=j+1

        self.tableWidget2.blockSignals(False)

    # slot for when active layer selection has changed
    def layerSelected(self, row, column):
        if column != 0:
            return

        self.layersSelected=[]
        for i in range(0, self.tableWidget2.rowCount()):
            item=self.tableWidget2.item(i,0)
            layerID=self.tableWidget2.item(i,1).data(Qt.ItemDataRole.UserRole)
            if item and item.checkState()==Qt.CheckState.Checked:
                self.layersSelected.append(layerID)
            elif layerID in self.layersSelected:
                self.layersSelected.remove(layerID)

    # slot for when active band selection has changed
    def bandSelected(self,action):
        layerID=action.data()[0]
        layerBand=action.data()[1]
        j=action.data()[2]
        toggleAll=action.data()[3]
        activeBands = self.layerBands[layerID] if (layerID in self.layerBands) else []

        # special actions All/None
        if layerBand == -1:
            for layer in self.legend: #self.legend
                if layer.id() == layerID:
                    if toggleAll:
                        activeBands = list(range(1,self.countBands(layer)+1))
                    else:
                        activeBands = []
                    # toggle all band# actions
                    group=action.parent()
                    if group and not isinstance(group, QActionGroup):
                        group=None
                    if group:
                        group.blockSignals(True)
                        for a in group.actions():
                            if a.isCheckable():
                                a.setChecked(toggleAll)
                        group.blockSignals(False)

        # any Band# action
        else:
            if action.isChecked():
                activeBands.append(layerBand)
            else:
                if layerBand in activeBands:
                    activeBands.remove(layerBand)
            activeBands.sort()

        self.layerBands[layerID]=activeBands

        # update UI
        item = QTableWidgetItem(str(activeBands))
        item.setToolTip(str(activeBands))
        self.tableWidget2.setItem(j, 3, item)


    # event filter for band selection menu, do not close after toggling each band
    def eventFilter(self, obj, event):
        if event.type() in [QtCore.QEvent.MouseButtonRelease]:
            if isinstance(obj, QMenu):
                if obj.activeAction():
                    if not obj.activeAction().menu(): #if the selected action does not have a submenu
                        #eat the event, but trigger the function
                        obj.activeAction().trigger()
                        return True    
        return super(ValueWidget, self).eventFilter(obj, event)

    def shouldPrintValues(self):
        return  self.isVisible() and not self.visibleRegion().isEmpty() \
                and self.isActive and self.tabWidget.currentIndex()!=2 

    def toolMoved(self, position):        
        if self.shouldPrintValues() and not self.cbxClick.isChecked():
            self.printValue(self.canvas.getCoordinateTransform().toMapCoordinates(position))

    def toolPressed(self, position):
        if self.shouldPrintValues() and self.cbxClick.isChecked():
            self.printValue(self.canvas.getCoordinateTransform().toMapCoordinates(position))
            
    def currentDatasetsForDatasetGroup(self, layer,dataset_group):
        #dataset_group = self.current_dataset_group()
        if layer.temporalProperties().isActive and self.canvas.mapSettings().isTemporal():
            timeRange = self.canvas.temporalRange()
            dataset_index = layer.datasetIndexAtTime(timeRange, dataset_group).dataset()
        else:
            dataset_index = layer.staticScalarDatasetIndex().dataset()

        if dataset_index < 0:
            return [0] #if error, return the first dataset, 0
        else:
            return [dataset_index]
